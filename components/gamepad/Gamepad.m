#import <Cocoa/Cocoa.h>
#import <ApplicationServices/ApplicationServices.h>
#import <GameController/GameController.h>
#import <IOKit/hidsystem/ev_keymap.h>
#import <IOKit/hidsystem/IOLLEvent.h>
#import "Mapping.m"
#import <dlfcn.h>

static GCController *xbox(void) {
    for (GCController *controller in GCController.controllers)
        if ([controller.extendedGamepad isKindOfClass:GCXboxGamepad.class]) return controller;
    return nil;
}

static Frame sample(GCXboxGamepad *g) {
    // These properties are nullable, including Share on older Xbox controllers.
    GCControllerButtonInput *inputs[] = {
        g.buttonA, g.buttonB, g.buttonX, g.buttonY, g.leftShoulder, g.rightShoulder,
        g.dpad.up, g.dpad.down, g.dpad.left, g.dpad.right, g.leftThumbstickButton,
        g.rightThumbstickButton, g.buttonOptions, g.buttonMenu, g.buttonShare
    };
    Frame frame = {
        .lx = g.leftThumbstick.xAxis.value, .ly = g.leftThumbstick.yAxis.value,
        .rx = g.rightThumbstick.xAxis.value, .ry = g.rightThumbstick.yAxis.value,
        .triggers = {g.leftTrigger.value, g.rightTrigger.value}
    };
    for (int i = 0; i < LT; i++)
        if (inputs[i].pressed) frame.buttons |= 1u << i;
    return frame;
}

static void post(CGEventRef event) {
    if (!event) return;
    // A click can be created before the session processes our Command-up.
    // Only a physical Command key should turn a controller click into Cmd-click.
    CGEventType type = CGEventGetType(event);
    if (type >= kCGEventLeftMouseDown && type <= kCGEventRightMouseDragged) {
        CGEventFlags mask = kCGEventFlagMaskCommand | NX_DEVICELCMDKEYMASK | NX_DEVICERCMDKEYMASK;
        CGEventFlags flags = CGEventGetFlags(event);
        if (flags & mask) {
            CGEventFlags hardware = CGEventSourceFlagsState(kCGEventSourceStateHIDSystemState);
            CGEventSetFlags(event, (flags & ~mask) | (hardware & mask));
        }
    }
    CGEventPost(kCGSessionEventTap, event);
    CFRelease(event);
}

static CGPoint cursor(void) {
    CGEventRef event = CGEventCreate(NULL);
    CGPoint point = CGEventGetLocation(event);
    CFRelease(event);
    return point;
}

static void keyEvent(CGKeyCode code, BOOL down, CGEventFlags flags) {
    CGEventRef event = CGEventCreateKeyboardEvent(NULL, code, down);
    if (event) CGEventSetFlags(event, flags);
    post(event);
}

static void tapKey(CGKeyCode code, CGEventFlags flags) {
    keyEvent(code, YES, flags);
    keyEvent(code, NO, flags);
}

static id axValue(id element, CFStringRef attribute) {
    CFTypeRef value = NULL;
    if (element) AXUIElementCopyAttributeValue((__bridge AXUIElementRef)element, attribute, &value);
    return CFBridgingRelease(value);
}

// Launchpad belongs to Dock, not the frontmost app. Check its grid only on
// direction presses, including when Launchpad was opened without the controller.
static BOOL launchpadVisible(void) {
    NSRunningApplication *dock = [NSRunningApplication
        runningApplicationsWithBundleIdentifier:@"com.apple.dock"].firstObject;
    if (!dock) return NO;
    id agent = CFBridgingRelease(AXUIElementCreateApplication(dock.processIdentifier));
    if (!agent) return NO;
    AXUIElementSetMessagingTimeout((__bridge AXUIElementRef)agent, 0.05);
    for (id group in axValue(agent, kAXChildrenAttribute)) {
        if (![axValue(group, kAXRoleAttribute) isEqual:@"AXGroup"]) continue;
        for (id child in axValue(group, kAXChildrenAttribute))
            if ([axValue(child, kAXRoleAttribute) isEqual:@"AXGrid"]) return YES;
    }
    return NO;
}

#import "Keyboard.m"

// Use the system Input menu's Show/Hide Keyboard Viewer command. AXPress on a
// menu bar item can block until its menu closes, so bound the wait and poll.
static BOOL toggleKeyboardViewer(void) {
    NSRunningApplication *agent = [NSRunningApplication
        runningApplicationsWithBundleIdentifier:@"com.apple.TextInputMenuAgent"].firstObject;
    if (!agent || !AXIsProcessTrusted()) return NO;
    id app = CFBridgingRelease(AXUIElementCreateApplication(agent.processIdentifier));
    id bar = axValue(app, kAXExtrasMenuBarAttribute);
    id item = [axValue(bar, kAXChildrenAttribute) firstObject];
    if (!item) return NO;
    AXUIElementRef button = (__bridge AXUIElementRef)item;
    AXUIElementSetMessagingTimeout(button, 0.08);
    AXUIElementPerformAction(button, kAXPressAction);
    id menu = nil;
    for (int i = 0; i < 12; i++) {
        [NSThread sleepForTimeInterval:0.025];
        menu = [axValue(item, kAXChildrenAttribute) firstObject];
        for (id row in axValue(menu, kAXChildrenAttribute)) {
            if (![axValue(row, kAXIdentifierAttribute) isEqual:@"toggle"]) continue;
            // The identifier is shared by Show and Hide in the Input menu.
            if (AXUIElementPerformAction((__bridge AXUIElementRef)row, kAXPressAction) == kAXErrorSuccess)
                return YES;
            AXUIElementPerformAction((__bridge AXUIElementRef)menu, kAXCancelAction);
            return NO;
        }
    }
    if (menu) AXUIElementPerformAction((__bridge AXUIElementRef)menu, kAXCancelAction);
    return NO;
}

static void tap(NSString *action) {
    if ([action hasPrefix:@"scroll-"]) {
        post(CGEventCreateScrollWheelEvent(NULL, kCGScrollEventUnitLine, 1,
                                          [action isEqual:@"scroll-up"] ? 1 : -1));
    } else if ([action isEqual:@"rightclick"]) {
        CGPoint point = cursor();
        post(CGEventCreateMouseEvent(NULL, kCGEventRightMouseDown, point, kCGMouseButtonRight));
        post(CGEventCreateMouseEvent(NULL, kCGEventRightMouseUp, point, kCGMouseButtonRight));
    } else if ([action isEqual:@"page-left"] || [action isEqual:@"page-right"]) {
        int width = (int)(NSScreen.mainScreen.visibleFrame.size.width * 0.8);
        post(CGEventCreateScrollWheelEvent(NULL, kCGScrollEventUnitPixel, 2, 0,
                                          [action isEqual:@"page-left"] ? width : -width));
    } else if ([action isEqual:@"pause"] || [action isEqual:@"play"]) {
        // The keyboard play/pause key is a toggle. Send discrete transport commands.
        static Boolean (*sendCommand)(int, CFDictionaryRef);
        static dispatch_once_t once;
        dispatch_once(&once, ^{
            void *framework = dlopen("/System/Library/PrivateFrameworks/MediaRemote.framework/MediaRemote", RTLD_LAZY);
            if (framework) sendCommand = dlsym(framework, "MRMediaRemoteSendCommand");
        });
        if (sendCommand) sendCommand([action isEqual:@"play"] ? 0 : 1, NULL);
        else NSLog(@"MediaRemote unavailable: %@", action);
    } else if ([action hasPrefix:@"volume-"] || [action hasPrefix:@"brightness-"] ||
               [action isEqual:@"previous"] || [action isEqual:@"next"]) {
        int key = [action isEqual:@"volume-up"] ? NX_KEYTYPE_SOUND_UP :
                  [action isEqual:@"volume-down"] ? NX_KEYTYPE_SOUND_DOWN :
                  [action isEqual:@"brightness-up"] ? NX_KEYTYPE_BRIGHTNESS_UP :
                  [action isEqual:@"brightness-down"] ? NX_KEYTYPE_BRIGHTNESS_DOWN :
                  [action isEqual:@"previous"] ? NX_KEYTYPE_PREVIOUS : NX_KEYTYPE_NEXT;
        for (int state = NX_KEYDOWN; state <= NX_KEYUP; state++) {
            NSEvent *event = [NSEvent otherEventWithType:NSEventTypeSystemDefined location:NSZeroPoint
                modifierFlags:0 timestamp:0 windowNumber:0 context:nil subtype:NX_SUBTYPE_AUX_CONTROL_BUTTONS
                data1:(key << 16) | (state << 8) data2:-1];
            if (event.CGEvent) CGEventPost(kCGSessionEventTap, event.CGEvent);
        }
    } else if (keys()[action]) {
        CGEventFlags flags = [action hasPrefix:@"cmd+"] ? kCGEventFlagMaskCommand : 0;
        if ([action containsString:@"shift+"]) flags |= kCGEventFlagMaskShift;
        // Balance one-shot shortcuts. Held app switching has its own release path.
        CGEventFlags hardware = flags ? CGEventSourceFlagsState(kCGEventSourceStateHIDSystemState) : 0;
        CGEventFlags owned = flags & ~hardware;
        if (owned & kCGEventFlagMaskCommand) keyEvent(kVK_Command, YES, kCGEventFlagMaskCommand);
        if (owned & kCGEventFlagMaskShift) keyEvent(kVK_Shift, YES, flags);
        tapKey([keys()[action] unsignedShortValue], flags);
        if (owned & kCGEventFlagMaskShift) keyEvent(kVK_Shift, NO, flags & ~kCGEventFlagMaskShift);
        if (owned & kCGEventFlagMaskCommand) keyEvent(kVK_Command, NO, hardware);
    }
}

@interface GamepadApp : NSObject <NSApplicationDelegate, NSMenuDelegate>
@end

@implementation GamepadApp {
    NSStatusItem *_item;
    NSPanel *_hintPanel;
    NSTimer *_hideHint;
    NSMenuItem *_device, *_pause, *_permission, *_config;
    GCController *_controller;
    Mapper *_mapper;
    KeyboardNavigator *_keyboard;
    double _nextKeyboardCheck;
    NSTimer *_timer;
    NSInteger _leftHolds;
    ClickSequence _sequence;
    BOOL _authorized;
    BOOL _postBlocked;
    BOOL _menuOpen, _keyboardPending, _handleHome;
    NSString *_path;
}

- (void)interruptClicks {
    _sequence.interrupted = YES;
}

- (void)emit:(NSString *)action down:(BOOL)down {
    // A manually closed viewer must not leak repeated deletes into the desktop.
    if (down && _mapper.keyboardVisible &&
        ([action isEqual:@"backspace"] || [action isEqual:@"space"] || [action isEqual:@"enter"]) &&
        (_keyboardPending || ![_keyboard refresh])) return;
    if (down && ![action isEqual:@"click"]) [self interruptClicks];
    if ([action isEqual:@"launchpad"]) {
        NSURL *url = [NSWorkspace.sharedWorkspace URLForApplicationWithBundleIdentifier:@"com.apple.launchpad.launcher"];
        if (!url || ![NSWorkspace.sharedWorkspace openURL:url]) [self showHint:@"启动台不可用"];
        return;
    }
    if ([action isEqual:@"key-shift"]) {
        keyEvent(kVK_Shift, down, down ? kCGEventFlagMaskShift : 0);
        return;
    }
    if ([action isEqual:@"key-chinese"] || [action isEqual:@"key-english"]) {
        if (down && !_keyboardPending && [_keyboard refresh] &&
            !requestSquirrelMode([action isEqual:@"key-english"])) {
            [self showHint:@"请用 Select 切换到鼠须管"];
        }
        return;
    }
    if ([action isEqual:@"key-input-source"]) {
        if (down) {
            if (!nextInputSource()) [self showHint:@"没有可切换的输入法"];
            else { [_keyboard hide]; _nextKeyboardCheck = 0; }
        }
        return;
    }
    if ([action isEqual:@"key-close"]) {
        if (!down || ![_keyboard refresh]) return;
        action = @"keyboard-viewer";
    }
    if ([action hasPrefix:@"key-"]) {
        if (down && !_keyboardPending && !_leftHolds) [_keyboard navigate:action];
    } else if ([action isEqual:@"keyboard-viewer"]) {
        if (!down || _keyboardPending) return;
        _keyboardPending = YES;
        dispatch_async(dispatch_get_global_queue(QOS_CLASS_USER_INITIATED, 0), ^{
            BOOL ok = toggleKeyboardViewer();
            dispatch_async(dispatch_get_main_queue(), ^{
                self->_keyboardPending = NO;
                self->_nextKeyboardCheck = 0;
                if (!ok) [self showHint:@"请启用输入法菜单"];
            });
        });
    } else if ([action isEqual:@"switch-hold"]) {
        keyEvent(kVK_Command, down, down ? kCGEventFlagMaskCommand : 0);
        if (down) tapKey(kVK_Tab, kCGEventFlagMaskCommand);
    } else if ([action hasPrefix:@"switch-"]) {
        if (!down) return;
        if ([action isEqual:@"switch-cancel"]) tapKey(kVK_Escape, kCGEventFlagMaskCommand);
        else tapKey(kVK_Tab, kCGEventFlagMaskCommand |
                    ([action isEqual:@"switch-left"] ? kCGEventFlagMaskShift : 0));
    } else if ([action isEqual:@"click"]) {
        // RT and RSB can be held together. Release only after the last one lifts.
        if (down) {
            if (++_leftHolds > 1) return;
        } else if (!_leftHolds || --_leftHolds > 0) {
            return;
        }
        post(leftButtonEvent(&_sequence, down, cursor(), NSProcessInfo.processInfo.systemUptime,
                             NSEvent.doubleClickInterval));
    } else if (down) {
        tap(action);
    }
}

- (void)move:(CGPoint)delta {
    CGPoint from = cursor();
    CGPoint target = CGPointMake(from.x + delta.x, from.y + delta.y);
    // Accept motion into an adjacent display before clamping at an outer edge.
    CGDirectDisplayID display;
    uint32_t count = 0;
    CGRect bounds = CGRectZero;
    if (CGGetDisplaysWithPoint(target, 1, &display, &count) == kCGErrorSuccess && !count &&
        CGGetDisplaysWithPoint(from, 1, &display, &count) == kCGErrorSuccess && count)
        bounds = CGDisplayBounds(display);
    CGEventRef event = pointerEvent(target, delta, bounds, _leftHolds > 0);
    if (event) trackClickMotion(&_sequence, CGEventGetLocation(event));
    post(event);
}

- (void)refresh {
    NSString *status = !_mapper.mapping ? @"映射文件无效" : _postBlocked ? @"辅助功能已开启，键鼠事件仍被拒绝" :
                       !_authorized ? @"需要辅助功能权限" :
                       _mapper.paused ? @"已暂停" : !_controller ? @"等待 Xbox 手柄" : @"遥控中";
    // The CLI's own privacy context can differ from the GUI's. Report the GUI's
    // decision only for the process actually running at this bundle path.
    [NSUserDefaults.standardUserDefaults setObject:@{@"pid": @(getpid()), @"state": status}
                                           forKey:@"RuntimeStatus"];
    NSString *symbol = _mapper.paused ? @"pause.circle" : @"gamecontroller";
    _item.button.image = [NSImage imageWithSystemSymbolName:symbol accessibilityDescription:status];
    _item.button.title = !_mapper.mapping || !_authorized ? @"!" : @"";
    _item.button.toolTip = [@"Workbench Gamepad · " stringByAppendingString:status];
    _device.title = _controller ? [NSString stringWithFormat:@"%@ · %@", _controller.vendorName, status]
                                : [@"未连接 · " stringByAppendingString:status];
    _pause.title = _mapper.paused ? @"恢复遥控  (View + Menu)" : @"暂停遥控  (View + Menu)";
    _permission.hidden = _authorized;
    _permission.title = _postBlocked ? @"查看键鼠权限修复方法…" : @"授权辅助功能…";
    _config.title = _mapper.mapping ? @"编辑按键映射…" : @"映射无效，点击修正…";
}

- (void)resetInput {
    [_keyboard hide];
    _mapper.keyboardVisible = NO;
    _nextKeyboardCheck = 0;
    [_mapper reset];
    _sequence = (ClickSequence){0};
}

- (void)reload {
    [self resetInput];
    _mapper.mapping = readMapping(_path);
    [self refresh];
}

- (void)updateDevice {
    // The shared menu only hosts controls. It never receives input privileges.
    NSString *path = [NSBundle.mainBundle objectForInfoDictionaryKey:@"WBMenuPath"];
    BOOL shared = NO;
    for (NSRunningApplication *app in [NSRunningApplication runningApplicationsWithBundleIdentifier:@"org.workbench.menubar"]) {
        if ([app.bundleURL.path isEqual:path]) {
            shared = YES;
            break;
        }
    }
    if (_item.visible == shared) _item.visible = !shared;
    GCController *device = [_controller.extendedGamepad isKindOfClass:GCXboxGamepad.class] &&
                           [GCController.controllers containsObject:_controller] ? _controller : xbox();
    // On macOS the first negative PostEvent preflight can stick for the
    // lifetime of this process. Don't call it before the user grants access.
    BOOL trusted = AXIsProcessTrusted();
    BOOL authorized = trusted && CGPreflightPostEventAccess();
    BOOL postBlocked = trusted && !authorized;
    // The Dock handles Home even when a background app disables its gesture.
    // Only take over when the user has disabled the system shortcut.
    NSDictionary *prefs = [NSUserDefaults.standardUserDefaults persistentDomainForName:@"com.apple.GameController"];
    BOOL handleHome = [prefs[@"bluetoothPrefsMenuLongPressAction"] isEqual:@0] &&
        [NSWorkspace.sharedWorkspace URLForApplicationWithBundleIdentifier:@"com.apple.launchpad.launcher"] != nil;
    if (_controller == device && _authorized == authorized && _postBlocked == postBlocked &&
        _handleHome == handleHome) return;
    _handleHome = handleHome;
    if (_controller != device || !handleHome || !authorized)
        _controller.extendedGamepad.buttonHome.preferredSystemGestureState = GCSystemGestureStateEnabled;
    if (device && handleHome && authorized)
        device.extendedGamepad.buttonHome.preferredSystemGestureState = GCSystemGestureStateAlwaysReceive;
    [self resetInput];
    _controller = device;
    _authorized = authorized;
    _postBlocked = postBlocked;
    [_timer invalidate];
    _timer = nil;
    if (_controller && _authorized) {
        _timer = [NSTimer scheduledTimerWithTimeInterval:1.0/60 target:self selector:@selector(tick:)
                                               userInfo:nil repeats:YES];
    }
    [self refresh];
}

- (void)tick:(NSTimer *)timer {
    if (_menuOpen || !_mapper.mapping || !_authorized) return;
    double now = NSProcessInfo.processInfo.systemUptime;
    if (!_mapper.paused && !_keyboardPending && now >= _nextKeyboardCheck) {
        BOOL visible = [_keyboard refresh];
        // Only on entry. Reapplying on every poll would undo manual language changes.
        if (visible && !_mapper.keyboardVisible) requestSquirrelMode(NO);
        _mapper.keyboardVisible = visible;
        _nextKeyboardCheck = now + 0.25;
    }
    BOOL wasPaused = _mapper.paused, wasSlow = _mapper.slowPointer;
    Frame frame = sample((GCXboxGamepad *)_controller.extendedGamepad);
    frame.home = _handleHome && _controller.extendedGamepad.buttonHome.pressed;
    [_mapper tick:frame time:NSProcessInfo.processInfo.systemUptime];
    if (_mapper.paused != wasPaused) [self savePause];
    if (_mapper.slowPointer != wasSlow) {
        [NSUserDefaults.standardUserDefaults setBool:_mapper.slowPointer forKey:@"SlowPointer"];
        [self showHint:_mapper.slowPointer ? @"右摇杆 · 慢速" : @"右摇杆 · 快速"];
        [self refresh];
    }
}

- (void)showHint:(NSString *)text {
    // A non-activating overlay follows the pointer, including in full-screen spaces.
    if (!_hintPanel) {
        _hintPanel = [[NSPanel alloc] initWithContentRect:NSMakeRect(0, 0, 154, 42)
            styleMask:NSWindowStyleMaskBorderless | NSWindowStyleMaskNonactivatingPanel
            backing:NSBackingStoreBuffered defer:NO];
        _hintPanel.opaque = NO;
        _hintPanel.backgroundColor = NSColor.clearColor;
        _hintPanel.ignoresMouseEvents = YES;
        _hintPanel.level = NSStatusWindowLevel;
        _hintPanel.collectionBehavior = NSWindowCollectionBehaviorCanJoinAllSpaces |
                                         NSWindowCollectionBehaviorFullScreenAuxiliary;
        NSVisualEffectView *view = [[NSVisualEffectView alloc] initWithFrame:_hintPanel.contentView.bounds];
        view.material = NSVisualEffectMaterialHUDWindow;
        view.state = NSVisualEffectStateActive;
        view.wantsLayer = YES;
        view.layer.cornerRadius = 12;
        view.layer.masksToBounds = YES;
        _hintPanel.contentView = view;
    }
    NSRect frame = NSScreen.mainScreen.frame;
    for (NSScreen *screen in NSScreen.screens)
        if (NSPointInRect(NSEvent.mouseLocation, screen.frame)) frame = screen.frame;
    NSTextField *label = [NSTextField labelWithString:text];
    label.font = [NSFont systemFontOfSize:15 weight:NSFontWeightMedium];
    [label sizeToFit];
    [label setFrameOrigin:NSMakePoint(round((154-label.frame.size.width)/2), round((42-label.frame.size.height)/2))];
    _hintPanel.contentView.subviews = @[label];
    [_hintPanel setFrameOrigin:NSMakePoint(NSMidX(frame)-77, NSMinY(frame)+96)];
    [_hintPanel orderFrontRegardless];
    [_hideHint invalidate];
    NSPanel *panel = _hintPanel;
    _hideHint = [NSTimer scheduledTimerWithTimeInterval:0.9 repeats:NO block:^(__unused NSTimer *timer) {
        [panel orderOut:nil];
    }];
}

- (void)savePause {
    [_keyboard hide];
    _mapper.keyboardVisible = NO;
    _nextKeyboardCheck = 0;
    _sequence.interrupted = YES;
    [NSUserDefaults.standardUserDefaults setBool:_mapper.paused forKey:@"Paused"];
    [self refresh];
}

- (void)toggle {
    [self resetInput];
    _mapper.paused = !_mapper.paused;
    [self savePause];
}

- (void)authorize {
    // A separate PostEvent request can leave an explicit denial in place even
    // after the user enables Accessibility. Request only the permission shown.
    NSDictionary *options = @{(__bridge NSString *)kAXTrustedCheckOptionPrompt: @YES};
    if (!AXIsProcessTrustedWithOptions((__bridge CFDictionaryRef)options)) return;
    [self updateDevice];
    if (!_postBlocked) return;
    NSAlert *alert = [NSAlert new];
    alert.messageText = @"辅助功能已开启，键鼠事件仍被拒绝";
    alert.informativeText = @"请先退出并重新打开应用。若问题仍在，退出应用后在终端执行以下命令，仅重置本应用的键鼠事件权限，再打开应用。\n\ntccutil reset PostEvent org.workbench.gamepad";
    [alert runModal];
}

- (void)edit {
    NSWorkspace *workspace = NSWorkspace.sharedWorkspace;
    NSURL *editor = [workspace URLForApplicationWithBundleIdentifier:@"com.apple.TextEdit"];
    if (editor) {
        [workspace openURLs:@[[NSURL fileURLWithPath:_path]] withApplicationAtURL:editor
              configuration:NSWorkspaceOpenConfiguration.configuration completionHandler:nil];
    }
}

- (void)menuWillOpen:(NSMenu *)menu {
    _menuOpen = YES;
    [self resetInput];
}

- (void)menuDidClose:(NSMenu *)menu {
    _menuOpen = NO;
}

- (BOOL)applicationShouldHandleReopen:(NSApplication *)app hasVisibleWindows:(BOOL)visible {
    if (!_menuOpen) [_item.menu popUpMenuPositioningItem:nil atLocation:NSEvent.mouseLocation inView:nil];
    return NO;
}

- (void)applicationDidFinishLaunching:(NSNotification *)note {
    _path = [NSBundle.mainBundle objectForInfoDictionaryKey:@"WBMappingPath"];
    _keyboard = [KeyboardNavigator new];
    _mapper = [Mapper new];
    _mapper.slowPointer = [NSUserDefaults.standardUserDefaults boolForKey:@"SlowPointer"];
    _mapper.paused = [NSUserDefaults.standardUserDefaults boolForKey:@"Paused"];
    __weak GamepadApp *weakSelf = self;
    _mapper.launchpadVisible = ^BOOL{ return launchpadVisible(); };
    _mapper.emit = ^(NSString *action, BOOL down) { [weakSelf emit:action down:down]; };
    _mapper.scroll = ^(CGPoint delta) {
        [weakSelf interruptClicks];
        post(CGEventCreateScrollWheelEvent(NULL, kCGScrollEventUnitPixel, 2,
                                           (int32_t)delta.y, (int32_t)delta.x));
    };
    _mapper.move = ^(CGPoint delta) { [weakSelf move:delta]; };

    _item = [NSStatusBar.systemStatusBar statusItemWithLength:NSVariableStatusItemLength];
    NSMenu *menu = [NSMenu new];
    menu.delegate = self;
    _device = [menu addItemWithTitle:@"手柄" action:NULL keyEquivalent:@""];
    _permission = [menu addItemWithTitle:@"授权辅助功能…" action:@selector(authorize) keyEquivalent:@""];
    _pause = [menu addItemWithTitle:@"暂停" action:@selector(toggle) keyEquivalent:@""];
    [menu addItem:NSMenuItem.separatorItem];
    _config = [menu addItemWithTitle:@"编辑按键映射…" action:@selector(edit) keyEquivalent:@""];
    [menu addItemWithTitle:@"重新载入映射" action:@selector(reload) keyEquivalent:@""];
    [menu addItem:NSMenuItem.separatorItem];
    [menu addItemWithTitle:@"退出 Workbench Gamepad" action:@selector(terminate:) keyEquivalent:@"q"];
    for (NSMenuItem *item in menu.itemArray) if (item.action && item.action != @selector(terminate:)) item.target = self;
    _item.menu = menu;
    GCController.shouldMonitorBackgroundEvents = YES;
    [self reload];
    for (NSString *name in @[GCControllerDidConnectNotification, GCControllerDidDisconnectNotification]) {
        [NSNotificationCenter.defaultCenter addObserverForName:name object:nil queue:NSOperationQueue.mainQueue
            usingBlock:^(__unused NSNotification *notification) { [weakSelf updateDevice]; }];
    }
    [self updateDevice];
    [NSTimer scheduledTimerWithTimeInterval:1 repeats:YES block:^(__unused NSTimer *timer) { [weakSelf updateDevice]; }];
}

- (void)applicationWillTerminate:(NSNotification *)note {
    [self resetInput];
    [NSUserDefaults.standardUserDefaults removeObjectForKey:@"RuntimeStatus"];
}
@end

int main(int argc, const char **argv) {
    @autoreleasepool {
        NSBundle *bundle = NSBundle.mainBundle;
        if (argc == 2 && !strcmp(argv[1], "--check")) {
            NSString *path = [bundle objectForInfoDictionaryKey:@"WBMappingPath"];
            if (readMapping(path)) return 0;
            fprintf(stderr, "无效的按键映射，请检查 %s\n", path.fileSystemRepresentation);
            return 1;
        }
        if (argc == 2 && (!strcmp(argv[1], "--status") || !strcmp(argv[1], "--stop") || !strcmp(argv[1], "--running"))) {
            BOOL stop = !strcmp(argv[1], "--stop");
            pid_t running = 0;
            for (NSRunningApplication *app in [NSRunningApplication runningApplicationsWithBundleIdentifier:bundle.bundleIdentifier]) {
                if (app.processIdentifier == getpid() || ![app.bundleURL.path isEqual:bundle.bundlePath]) continue;
                running = app.processIdentifier;
                if (stop && ![app terminate]) return 1;
            }
            if (!strcmp(argv[1], "--running")) return running ? 0 : 1;
            if (stop) return 0;
            NSDictionary *info = [NSUserDefaults.standardUserDefaults dictionaryForKey:@"RuntimeStatus"];
            if (running && [info[@"pid"] intValue] == running)
                printf("菜单栏应用：运行中 · %s\n", [info[@"state"] UTF8String]);
            else
                puts(running ? "菜单栏应用：运行中" : "菜单栏应用：未运行");
            printf("右摇杆：%s\n", [NSUserDefaults.standardUserDefaults boolForKey:@"SlowPointer"] ? "慢速" : "快速");
            (void)GCController.controllers;
            [NSRunLoop.currentRunLoop runUntilDate:[NSDate dateWithTimeIntervalSinceNow:0.5]];
            GCController *device = xbox();
            if (!device) puts("未检测到 Xbox 手柄");
            else printf("%s · Share %s\n", device.vendorName.UTF8String,
                        ((GCXboxGamepad *)device.extendedGamepad).buttonShare ? "可用" : "不可用");
            return 0;
        }
        [NSApplication sharedApplication];
        __attribute__((objc_precise_lifetime)) GamepadApp *delegate = [GamepadApp new];
        NSApp.delegate = delegate;
        [NSApp run];
    }
    return 0;
}
