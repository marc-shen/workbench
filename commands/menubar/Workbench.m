#import <Cocoa/Cocoa.h>

static NSRunningApplication *instance(void) {
    NSBundle *bundle = NSBundle.mainBundle;
    for (NSRunningApplication *app in [NSRunningApplication runningApplicationsWithBundleIdentifier:bundle.bundleIdentifier]) {
        if (app.processIdentifier != getpid() && [app.bundleURL.path isEqual:bundle.bundlePath]) return app;
    }
    return nil;
}

static NSString *setting(NSString *key) {
    return [NSBundle.mainBundle objectForInfoDictionaryKey:key];
}

static void openUpdate(NSWorkspace *workspace, NSURL *script, void (^failed)(void)) {
    if (!script) { failed(); return; }
    void (^useTerminal)(void) = ^{
        NSURL *terminal = [workspace URLForApplicationWithBundleIdentifier:@"com.apple.Terminal"];
        if (!terminal) { failed(); return; }
        [workspace openURLs:@[script] withApplicationAtURL:terminal
              configuration:NSWorkspaceOpenConfiguration.configuration
            completionHandler:^(__unused NSRunningApplication *app, NSError *error) {
                if (error) dispatch_async(dispatch_get_main_queue(), failed);
            }];
    };
    NSURL *wezterm = [workspace URLForApplicationWithBundleIdentifier:@"com.github.wez.wezterm"];
    if (!wezterm) { useTerminal(); return; }

    // A running app ignores new launch arguments on reopen. Use a separate
    // window and pass the script as $1, never interpolate a path in shell code.
    NSWorkspaceOpenConfiguration *config = NSWorkspaceOpenConfiguration.configuration;
    config.createsNewApplicationInstance = YES;
    config.arguments = @[@"start", @"--always-new-process", @"--class", @"org.workbench.updates",
                         @"--cwd", NSHomeDirectory(),
                         @"--", @"/bin/zsh", @"-lc",
                         @"\"$1\"; rc=$?; printf '\\nWB 退出码 %d，按回车关闭窗口…' \"$rc\"; IFS= read -r reply",
                         @"wb-update", script.path];
    [workspace openApplicationAtURL:wezterm configuration:config
        completionHandler:^(__unused NSRunningApplication *app, NSError *error) {
            // Never retry a command that ran and returned a nonzero status.
            if (error) dispatch_async(dispatch_get_main_queue(), useTerminal);
        }];
}

// Run off the main thread. Only structured reports feed the UI. Raw CLI logs
// may include network details, so never render them in an alert or a tooltip.
static NSData *invoke(NSArray *args) {
    NSTask *task = [NSTask new];
    task.executableURL = [NSURL fileURLWithPath:setting(@"WBPython")];
    task.arguments = [@[@"-B", setting(@"WBHelper")] arrayByAddingObjectsFromArray:args];
    NSMutableDictionary *env = NSProcessInfo.processInfo.environment.mutableCopy;
    env[@"SOFTWARE_HOME"] = setting(@"WBRoot");
    env[@"PATH"] = [setting(@"WBRoot") stringByAppendingString:@"/bin:/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin"];
    task.environment = env;
    task.standardInput = NSFileHandle.fileHandleWithNullDevice;
    task.standardError = NSFileHandle.fileHandleWithNullDevice;
    NSPipe *pipe = [NSPipe pipe];
    task.standardOutput = pipe;
    if (![task launchAndReturnError:nil]) return nil;
    NSData *data = [pipe.fileHandleForReading readDataToEndOfFile];
    [task waitUntilExit];
    return task.terminationStatus == 0 ? data : nil;
}

#import "Management.m"

static NSMenuItem *add(NSMenu *menu, NSString *title, NSString *symbol, id target, SEL action) {
    NSMenuItem *item = [menu addItemWithTitle:title action:action keyEquivalent:@""];
    item.target = target;
    if (symbol) item.image = [NSImage imageWithSystemSymbolName:symbol accessibilityDescription:title];
    return item;
}

// Use the input app's own observation. Checking Accessibility here would
// report Workbench's permissions and ask the user to trust the wrong app.
static NSDictionary *gamepadReport(NSString *root) {
    NSString *path = [root stringByAppendingPathComponent:@"apps/gamepad/current/Workbench Gamepad.app"];
    NSDictionary *info = CFBridgingRelease(CFPreferencesCopyAppValue(
        CFSTR("RuntimeStatus"), CFSTR("org.workbench.gamepad")));
    if (![info isKindOfClass:NSDictionary.class] || ![info[@"state"] isKindOfClass:NSString.class] ||
        ![info[@"pid"] isKindOfClass:NSNumber.class]) return nil;
    NSRunningApplication *app = [NSRunningApplication runningApplicationWithProcessIdentifier:[info[@"pid"] intValue]];
    return [app.bundleIdentifier isEqual:@"org.workbench.gamepad"] && [app.bundleURL.path isEqual:path]
        ? info : nil;
}

@interface PermissionRecovery : NSObject
@property BOOL attempted;
@property pid_t pendingPID;
@end

@implementation PermissionRecovery
- (BOOL)shouldRestart:(NSDictionary *)info {
    NSString *state = info[@"state"];
    if (![state isEqual:@"辅助功能已开启，键鼠事件仍被拒绝"]) {
        _pendingPID = 0;
        if ([@[@"需要辅助功能权限", @"遥控中", @"已暂停", @"等待 Xbox 手柄"] containsObject:state])
            _attempted = NO;
        return NO;
    }
    pid_t pid = [info[@"pid"] intValue];
    if (_attempted || pid <= 0) return NO;
    // Require two matching observations. A relaunch, missing report, or new
    // PID alone must never arm a second attempt for the same denial.
    if (_pendingPID != pid) {
        _pendingPID = pid;
        return NO;
    }
    _attempted = YES;
    return YES;
}
@end

@interface Workbench : NSObject <NSApplicationDelegate, NSMenuDelegate>
@end

@implementation Workbench {
    NSStatusItem *_item;
    NSMenu *_menu;
    NSMutableDictionary<NSString *, NSMenuItem *> *_rows;
    NSDictionary *_states;
    NSString *_busy;
    BOOL _refreshing;
    BOOL _again;
    PermissionRecovery *_recovery;
    NSString *_gamepadState;
    BOOL _recovering;
    ManagementWindow *_management;
    NSMenuItem *_padStatus, *_padPause, *_padPermission, *_padEdit, *_padReload, *_padQuit;
}

- (NSMenu *)gamepadMenu {
    NSMenu *menu = [[NSMenu alloc] initWithTitle:@"手柄控制"];
    menu.autoenablesItems = NO;
    _padStatus = add(menu, @"正在读取…", nil, nil, NULL);
    _padStatus.enabled = NO;
    _padPermission = add(menu, @"打开授权菜单…", @"hand.raised", self, @selector(control:));
    _padPermission.representedObject = @[@"gamepad", @"open"];
    _padPause = add(menu, @"暂停遥控", @"pause", self, @selector(control:));
    [menu addItem:NSMenuItem.separatorItem];
    _padEdit = add(menu, @"编辑按键映射…", @"square.and.pencil", self, @selector(control:));
    _padEdit.representedObject = @[@"gamepad", @"edit"];
    _padReload = add(menu, @"重新载入映射", @"arrow.clockwise", self, @selector(control:));
    _padReload.representedObject = @[@"gamepad", @"restart"];
    _padReload.toolTip = @"校验映射后重新启动手柄应用";
    [menu addItem:NSMenuItem.separatorItem];
    _padQuit = add(menu, @"退出 Workbench Gamepad", @"power", self, @selector(control:));
    _padQuit.representedObject = @[@"gamepad", @"stop"];
    return menu;
}

- (void)renderGamepadMenu:(NSString *)state running:(BOOL)running {
    _padStatus.title = state;
    BOOL paused = [state isEqual:@"已暂停"];
    BOOL ready = paused || [state isEqual:@"遥控中"] || [state isEqual:@"等待 Xbox 手柄"];
    _padPause.title = paused ? @"恢复遥控  (View + Menu)" : @"暂停遥控  (View + Menu)";
    _padPause.image = [NSImage imageWithSystemSymbolName:paused ? @"play" : @"pause" accessibilityDescription:nil];
    _padPause.representedObject = @[@"gamepad", paused ? @"resume" : @"pause"];
    _padPause.enabled = running && ready;
    _padPermission.hidden = ready;
    _padPermission.title = [state isEqual:@"需要辅助功能权限"] ? @"打开授权菜单…" : @"打开手柄应用菜单…";
    _padPermission.enabled = _padReload.enabled = _padQuit.enabled = running;
    _padEdit.title = [state isEqual:@"映射文件无效"] ? @"映射无效，点击修正…" : @"编辑按键映射…";
}

- (void)render {
    for (NSString *key in _rows) {
        NSMenuItem *row = _rows[key];
        NSString *state = [key isEqual:@"gamepad"] && _gamepadState ? _gamepadState : _states[key];
        if (!state) state = @"正在读取…";
        if ([key isEqual:@"gamepad"] && [state isEqual:@"辅助功能已开启，键鼠事件仍被拒绝"])
            state = _recovery.attempted ? @"键鼠权限未生效" : @"正在复查授权…";
        if ([_busy isEqual:key]) state = _recovering ? @"正在刷新授权…" : @"执行中…";
        NSMutableAttributedString *title = [[NSMutableAttributedString alloc] initWithString:row.representedObject];
        [title appendAttributedString:[[NSAttributedString alloc] initWithString:[@"   " stringByAppendingString:state]
            attributes:@{NSForegroundColorAttributeName:NSColor.secondaryLabelColor,
                         NSFontAttributeName:[NSFont menuFontOfSize:12]}]];
        row.attributedTitle = title;
        BOOL stopped = [@[@"未运行", @"已停止", @"已断开"] containsObject:state];
        BOOL missing = [@[@"未配置", @"未安装"] containsObject:state];
        for (NSMenuItem *entry in row.submenu.itemArray) {
            if (entry.action == @selector(runUpdate:)) {
                entry.enabled = !_busy;
                continue;
            }
            if (entry.hasSubmenu) {
                entry.enabled = !_busy && !missing;
                [self renderGamepadMenu:state running:entry.enabled && !stopped && _states != nil];
                continue;
            }
            NSString *action = [entry.representedObject lastObject];
            if (!action) continue;
            if ([action isEqual:@"open"]) {
                entry.enabled = !_busy && !missing;
            } else {
                entry.enabled = !_busy && !missing && ([action isEqual:@"start"] ? stopped : !stopped);
                if ([@[@"状态未知", @"待登录", @"待批准", @"控制器无响应"] containsObject:state])
                    entry.enabled = !_busy;
                if (!_states) entry.enabled = NO;
            }
        }
    }
}

- (void)checkGamepad {
    if (_busy) return;
    NSDictionary *info = gamepadReport(setting(@"WBRoot"));
    NSString *state = info[@"state"];
    if (state != _gamepadState && ![state isEqual:_gamepadState]) {
        _gamepadState = state;
        [_management refresh];
        if (!state) [self refresh];
        [self render];
    }
    BOOL attempted = _recovery.attempted;
    BOOL restart = [_recovery shouldRestart:info];
    if (attempted != _recovery.attempted) {
        [NSUserDefaults.standardUserDefaults setBool:_recovery.attempted forKey:@"GamepadRecoveryAttempted"];
    }
    if (!restart) return;
    _busy = @"gamepad";
    _recovering = YES;
    [self render];
    dispatch_async(dispatch_get_global_queue(QOS_CLASS_UTILITY, 0), ^{
        NSData *result = invoke(@[@"recover-gamepad"]);
        BOOL deferred = [result isEqualToData:[@"deferred\n" dataUsingEncoding:NSUTF8StringEncoding]];
        dispatch_async(dispatch_get_main_queue(), ^{
            if (deferred) {
                self->_recovery.attempted = NO;
                self->_recovery.pendingPID = 0;
                [NSUserDefaults.standardUserDefaults removeObjectForKey:@"GamepadRecoveryAttempted"];
            }
            self->_busy = nil;
            self->_recovering = NO;
            self->_gamepadState = nil;
            [self refresh];
        });
    });
}

- (void)refresh {
    if (_refreshing) {
        _again = YES;
        return;
    }
    _refreshing = YES;
    dispatch_async(dispatch_get_global_queue(QOS_CLASS_UTILITY, 0), ^{
        NSData *data = invoke(@[@"snapshot"]);
        NSDictionary *states = data ? [NSJSONSerialization JSONObjectWithData:data options:0 error:nil] : nil;
        dispatch_async(dispatch_get_main_queue(), ^{
            self->_refreshing = NO;
            if ([states isKindOfClass:NSDictionary.class]) self->_states = states;
            else {
                NSMutableDictionary *unknown = [NSMutableDictionary dictionary];
                for (NSString *key in self->_rows) unknown[key] = @"状态未知";
                self->_states = unknown;
            }
            [self render];
            if (self->_again) {
                self->_again = NO;
                [self refresh];
            }
        });
    });
}

- (void)menuWillOpen:(NSMenu *)menu {
    [self refresh];
}

- (void)control:(NSMenuItem *)sender {
    NSArray *pair = sender.representedObject;
    NSString *key = pair.firstObject, *action = pair.lastObject;
    if (_busy) return;
    if ([action isEqual:@"stop"] || [action isEqual:@"restart"]) {
        NSDictionary *warnings = @{
            @"emacs": @"此操作会关闭 Emacs 窗口，请先保存所有文件。",
            @"tailscale": @"当前 Tailscale 连接及依赖它的远程会话可能中断。",
            @"mihomo": @"代理和 TUN 可能中断。系统服务将通过终端请求管理员验证。",
            @"crossdesk": @"仅重启空闲的 CrossDesk。请先确认没有正在使用的远程会话。",
            @"ollama": @"正在进行的模型推理可能中断。"
        };
        if (warnings[key]) {
            NSAlert *alert = [NSAlert new];
            alert.messageText = [sender.title stringByAppendingString:@"？"];
            alert.informativeText = warnings[key];
            [alert addButtonWithTitle:@"取消"];
            [alert addButtonWithTitle:@"继续"];
            [NSApp activateIgnoringOtherApps:YES];
            if ([alert runModal] != NSAlertSecondButtonReturn) return;
        }
    }
    _busy = key;
    [self render];
    dispatch_async(dispatch_get_global_queue(QOS_CLASS_USER_INITIATED, 0), ^{
        BOOL ok = invoke([@[@"control"] arrayByAddingObjectsFromArray:pair]) != nil;
        dispatch_async(dispatch_get_main_queue(), ^{
            self->_busy = nil;
            [self refresh];
            [NSTimer scheduledTimerWithTimeInterval:3 repeats:NO block:^(__unused NSTimer *timer) {
                [self refresh];
                [self->_management refresh];
            }];
            if (!ok) {
                NSAlert *alert = [NSAlert new];
                alert.messageText = [sender.title stringByAppendingString:@"未完成"];
                alert.informativeText = [NSString stringWithFormat:@"请检查安装或正在运行的 WB 任务。在终端执行 wb services status %@ 查看状态。", key];
                [NSApp activateIgnoringOtherApps:YES];
                [alert runModal];
            }
        });
    });
}

- (void)addService:(NSString *)key name:(NSString *)name symbol:(NSString *)symbol open:(NSString *)open {
    NSMenuItem *row = add(_menu, name, symbol, nil, NULL);
    row.representedObject = name;
    _rows[key] = row;
    NSMenu *menu = [[NSMenu alloc] initWithTitle:name];
    menu.autoenablesItems = NO;
    row.submenu = menu;
    BOOL vpn = [key isEqual:@"tailscale"];
    NSArray *titles = @[open, [vpn ? @"连接 " : @"启动 " stringByAppendingString:name],
                       [vpn ? @"断开 " : @"停止 " stringByAppendingString:name],
                       [vpn ? @"重新连接 " : @"重启 " stringByAppendingString:name]];
    NSArray *symbols = @[@"arrow.up.forward.app", @"play", @"stop", @"arrow.clockwise"];
    NSArray *actions = @[@"open", @"start", @"stop", @"restart"];
    for (int i = 0; i < 4; i++) {
        if (i == 0 && [key isEqual:@"gamepad"]) {
            NSMenuItem *controls = add(menu, open, @"gamecontroller", nil, NULL);
            controls.submenu = [self gamepadMenu];
            continue;
        }
        if (i == 1) [menu addItem:NSMenuItem.separatorItem];
        if ([key isEqual:@"crossdesk"] && (i == 1 || i == 2)) continue;
        NSMenuItem *entry = add(menu, titles[i], symbols[i], self, @selector(control:));
        entry.representedObject = @[key, actions[i]];
        if ([key isEqual:@"mihomo"] && i) entry.toolTip = @"通过终端运行现有 WB 命令";
    }
}

// Only explicitly chosen actions open a terminal. The signed bundle contains
// each fixed command, including its prefix, alongside the menu description.
- (void)runUpdate:(NSMenuItem *)sender {
    NSDictionary *entry = sender.representedObject;
    NSString *command = [@"wb " stringByAppendingString:[entry[@"args"] componentsJoinedByString:@" "]];
    if ([entry[@"kind"] isEqual:@"upgrade"]) {
        NSAlert *alert = [NSAlert new];
        alert.messageText = [NSString stringWithFormat:@"确认执行 %@？", command];
        NSString *warning = entry[@"warning"];
        NSString *detail = @"请在终端查看进度和结果。部分操作需要管理员验证。";
        alert.informativeText = warning.length ? [NSString stringWithFormat:@"%@\n%@", warning, detail] : detail;
        [alert addButtonWithTitle:@"取消"];
        [alert addButtonWithTitle:@"继续"];
        [NSApp activateIgnoringOtherApps:YES];
        if ([alert runModal] != NSAlertSecondButtonReturn) return;
    }
    NSURL *script = [NSBundle.mainBundle URLForResource:entry[@"script"] withExtension:@"command"];
    openUpdate(NSWorkspace.sharedWorkspace, script, ^{
        NSAlert *alert = [NSAlert new];
        alert.messageText = @"无法打开更新命令";
        alert.informativeText = [NSString stringWithFormat:@"请在终端执行 %@，或重新安装 WB 菜单栏。", command];
        [NSApp activateIgnoringOtherApps:YES];
        [alert runModal];
    });
}

- (void)addUpdates:(NSDictionary *)item toMenu:(NSMenu *)menu {
    NSDictionary *symbols = @{@"update": @"arrow.triangle.2.circlepath", @"preview": @"list.bullet",
                              @"upgrade": @"arrow.down.circle"};
    for (NSDictionary *entry in item[@"entries"]) {
        if ([entry[@"kind"] isEqual:@"update"] && menu.numberOfItems)
            [menu addItem:NSMenuItem.separatorItem];
        NSMenuItem *action = add(menu, entry[@"title"], symbols[entry[@"kind"]], self, @selector(runUpdate:));
        action.representedObject = entry;
        action.toolTip = [@"wb " stringByAppendingString:[entry[@"args"] componentsJoinedByString:@" "]];
    }
}

- (void)buildUpdates:(NSArray *)catalog {
    NSMenu *updates = [[NSMenu alloc] initWithTitle:@"更新与升级"];
    add(_menu, updates.title, @"arrow.down.circle", nil, NULL).submenu = updates;
    NSMutableDictionary<NSString *, NSMenu *> *groups = [NSMutableDictionary dictionary];
    for (NSDictionary *item in catalog) {
        NSString *key = item[@"name"], *group = item[@"group"];
        if ([key isEqual:@"system"]) {
            [self addUpdates:item toMenu:updates];
            [updates addItem:NSMenuItem.separatorItem];
            continue;
        }
        NSMenu *parent = updates;
        if (group.length) {
            if (!groups[group]) {
                if (!groups.count) [updates addItem:NSMenuItem.separatorItem];
                groups[group] = [[NSMenu alloc] initWithTitle:group];
                add(updates, group, nil, nil, NULL).submenu = groups[group];
            }
            parent = groups[group];
        }
        NSMenu *submenu = [[NSMenu alloc] initWithTitle:item[@"title"]];
        add(parent, submenu.title, nil, nil, NULL).submenu = submenu;
        [self addUpdates:item toMenu:submenu];
        if (_rows[key]) [self addUpdates:item toMenu:_rows[key].submenu];
    }
}

- (NSMenu *)buildMenuWithUpdates:(NSArray *)catalog {
    _rows = [NSMutableDictionary dictionary];
    _menu = [NSMenu new];
    _menu.delegate = self;
    add(_menu, @"Workbench", nil, nil, NULL);
    [self addService:@"tailscale" name:@"Tailscale" symbol:@"network" open:@"打开 Tailscale"];
    [self addService:@"mihomo" name:@"Mihomo" symbol:@"globe" open:@"打开 Mihomo 面板"];
    [_menu addItem:NSMenuItem.separatorItem];
    [self addService:@"gamepad" name:@"Xbox 手柄" symbol:@"gamecontroller" open:@"打开手柄控制菜单"];
    [self addService:@"emacs" name:@"Emacs" symbol:@"square.and.pencil" open:@"打开 Emacs Client"];
    [self addService:@"crossdesk" name:@"CrossDesk" symbol:@"display.2" open:@"打开 CrossDesk"];
    [self addService:@"ollama" name:@"Ollama" symbol:@"cpu" open:@"打开本地 API"];
    [_menu addItem:NSMenuItem.separatorItem];
    [self buildUpdates:catalog];
    add(_menu, @"权限与后台管理…", @"slider.horizontal.3", self, @selector(showManagement)).keyEquivalent = @",";
    add(_menu, @"刷新状态", @"arrow.clockwise", self, @selector(refresh)).keyEquivalent = @"r";
    add(_menu, @"退出 WB 菜单栏", @"power", NSApp, @selector(terminate:)).keyEquivalent = @"q";
    [self render];
    return _menu;
}

- (NSMenu *)buildMenu {
    NSURL *catalog = [NSBundle.mainBundle URLForResource:@"Updates" withExtension:@"plist"];
    return [self buildMenuWithUpdates:[NSArray arrayWithContentsOfURL:catalog error:nil]];
}

- (void)showManagement {
    if (!_management) _management = [ManagementWindow new];
    [_management show];
    NSString *marker = [setting(@"WBRoot") stringByAppendingPathComponent:@"data/workbench/management-v1.seen"];
    [NSFileManager.defaultManager createDirectoryAtPath:marker.stringByDeletingLastPathComponent
                           withIntermediateDirectories:YES attributes:nil error:nil];
    if (![NSFileManager.defaultManager fileExistsAtPath:marker])
        [NSData.data writeToFile:marker options:NSDataWritingWithoutOverwriting error:nil];
}

- (BOOL)applicationShouldHandleReopen:(NSApplication *)app hasVisibleWindows:(BOOL)visible {
    [self showManagement];
    return YES;
}

- (void)applicationDidFinishLaunching:(NSNotification *)note {
    _item = [NSStatusBar.systemStatusBar statusItemWithLength:NSVariableStatusItemLength];
    _item.button.title = @"WB";
    _item.button.font = [NSFont systemFontOfSize:13 weight:NSFontWeightSemibold];
    _item.button.toolTip = @"Workbench";
    _item.menu = [self buildMenu];
    _recovery = [PermissionRecovery new];
    _recovery.attempted = [NSUserDefaults.standardUserDefaults boolForKey:@"GamepadRecoveryAttempted"];
    [self checkGamepad];
    if ([NSProcessInfo.processInfo.arguments containsObject:@"--setup"]) [self showManagement];
    [NSTimer scheduledTimerWithTimeInterval:2 repeats:YES block:^(__unused NSTimer *timer) { [self checkGamepad]; }];
    [self refresh];
    [NSTimer scheduledTimerWithTimeInterval:60 repeats:YES block:^(__unused NSTimer *timer) {
        [self refresh];
        [self->_management refresh];
    }];
}
@end

int main(int argc, const char *argv[]) {
    @autoreleasepool {
        if (argc == 2 && !strcmp(argv[1], "--check")) {
            NSFileManager *files = NSFileManager.defaultManager;
            NSURL *catalog = [NSBundle.mainBundle URLForResource:@"Updates" withExtension:@"plist"];
            if (!catalog || ![files isExecutableFileAtPath:setting(@"WBPython")] ||
                ![files isReadableFileAtPath:setting(@"WBHelper")]) return 1;
            NSArray *items = [NSArray arrayWithContentsOfURL:catalog error:nil];
            for (NSDictionary *item in items) {
                for (NSDictionary *entry in item[@"entries"]) {
                    NSURL *script = [NSBundle.mainBundle URLForResource:entry[@"script"] withExtension:@"command"];
                    if (!script || ![files isExecutableFileAtPath:script.path]) return 1;
                }
            }
            return items.count ? 0 : 1;
        }
        if (argc == 2 && !strcmp(argv[1], "--running")) return instance() ? 0 : 1;
        if (argc == 2 && !strcmp(argv[1], "--stop")) {
            NSRunningApplication *app = instance();
            return !app || [app terminate] ? 0 : 1;
        }
        if (argc == 2 && !strcmp(argv[1], "--status")) {
            puts(instance() ? "WB 菜单栏：运行中" : "WB 菜单栏：未运行");
            return 0;
        }
        [NSApplication sharedApplication];
        __attribute__((objc_precise_lifetime)) Workbench *delegate = [Workbench new];
        NSApp.delegate = delegate;
        [NSApp run];
    }
    return 0;
}
