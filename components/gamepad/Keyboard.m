// The macOS Keyboard Viewer exposes key frames but no AXPress action on keys.
// Keep the selection overlay non-activating so text stays in the original app.
static CGRect keyboardFrame(id element) {
    id position = axValue(element, kAXPositionAttribute);
    id size = axValue(element, kAXSizeAttribute);
    CGRect frame = CGRectZero;
    if (!position || !size ||
        !AXValueGetValue((__bridge AXValueRef)position, kAXValueCGPointType, &frame.origin) ||
        !AXValueGetValue((__bridge AXValueRef)size, kAXValueCGSizeType, &frame.size)) return CGRectZero;
    return frame;
}

static BOOL collectKeys(id group, NSMutableArray *keys, int depth) {
    if (depth > 8) return NO;
    BOOL keyboard = NO;
    for (id child in axValue(group, kAXChildrenAttribute)) {
        NSString *role = axValue(child, kAXRoleAttribute);
        if ([role isEqual:@"AXGroup"]) keyboard |= collectKeys(child, keys, depth+1);
        else if ([role isEqual:@"AXButton"] && depth > 0) {
            // Direct children of the window are close/minimize/settings.
            if (!keyboard) {
                NSString *title = axValue(child, kAXTitleAttribute);
                keyboard = [title isEqual:@"⇥"] || [title isEqual:@"⌫"] || [title isEqual:@"⏎"];
            }
            CGRect frame = keyboardFrame(child);
            if (!CGRectIsEmpty(frame)) [keys addObject:[NSValue valueWithRect:frame]];
        }
    }
    return keyboard;
}

@interface KeyboardNavigator : NSObject
- (BOOL)refresh;
- (void)hide;
- (void)navigate:(NSString *)action;
@end

@implementation KeyboardNavigator {
    NSPanel *_ring;
    NSArray<NSValue *> *_keys;
    NSUInteger _index;
    CGRect _bounds;
    pid_t _pid;
}

- (void)hide {
    [_ring orderOut:nil];
    _keys = nil;
    _pid = 0;
}

- (void)highlight {
    if (!_ring) {
        _ring = [[NSPanel alloc] initWithContentRect:NSZeroRect
            styleMask:NSWindowStyleMaskBorderless | NSWindowStyleMaskNonactivatingPanel
            backing:NSBackingStoreBuffered defer:NO];
        _ring.opaque = NO;
        _ring.backgroundColor = NSColor.clearColor;
        _ring.ignoresMouseEvents = YES;
        _ring.hasShadow = NO;
        _ring.level = NSScreenSaverWindowLevel;
        _ring.collectionBehavior = NSWindowCollectionBehaviorCanJoinAllSpaces |
                                   NSWindowCollectionBehaviorFullScreenAuxiliary;
        NSView *v = _ring.contentView;
        v.wantsLayer = YES;
        v.layer.borderWidth = 3;
        v.layer.cornerRadius = 7;
        v.layer.borderColor = NSColor.systemBlueColor.CGColor;
        v.layer.backgroundColor = [NSColor.systemBlueColor colorWithAlphaComponent:0.18].CGColor;
    }
    CGRect frame = _keys[_index].rectValue;
    frame.origin.y = NSMaxY(NSScreen.screens.firstObject.frame) - CGRectGetMaxY(frame);
    [_ring setFrame:NSInsetRect(frame, -1, -1) display:YES];
    [_ring orderFrontRegardless];
}

- (BOOL)refresh {
    NSRunningApplication *app = [NSRunningApplication
        runningApplicationsWithBundleIdentifier:@"com.apple.inputmethod.AssistiveControl"].firstObject;
    if (app) {
        id agent = CFBridgingRelease(AXUIElementCreateApplication(app.processIdentifier));
        for (id panel in axValue(agent, kAXWindowsAttribute)) {
            if (![axValue(panel, kAXSubroleAttribute) isEqual:@"AXAssistiveControlPanel"] ||
                [axValue(panel, kAXMinimizedAttribute) boolValue]) continue;
            CGRect bounds = keyboardFrame(panel);
            if (CGRectIsEmpty(bounds)) continue;
            if (_keys && _pid == app.processIdentifier && CGRectEqualToRect(_bounds, bounds)) return YES;
            NSMutableArray *keys = [NSMutableArray array];
            if (!collectKeys(panel, keys, 0) || !keys.count) continue;
            if (!_keys || _index >= keys.count) {
                _index = 0;
                double best = INFINITY;
                for (NSUInteger i = 0; i < keys.count; i++) {
                    CGRect key = [keys[i] rectValue];
                    double distance = hypot(CGRectGetMidX(key)-CGRectGetMidX(bounds),
                                            CGRectGetMidY(key)-CGRectGetMidY(bounds));
                    if (distance < best) { best = distance; _index = i; }
                }
            }
            _keys = keys;
            _bounds = bounds;
            _pid = app.processIdentifier;
            [self highlight];
            return YES;
        }
    }
    if (_keys) [self hide];
    return NO;
}

- (void)navigate:(NSString *)action {
    if (![self refresh]) return;
    if (![action isEqual:@"key-press"]) {
        _index = nextKeyIndex(_keys, _index, action);
        [self highlight];
        return;
    }
    CGRect key = _keys[_index].rectValue;
    CGPoint point = CGPointMake(CGRectGetMidX(key), CGRectGetMidY(key));
    // Recheck the actual hit target before posting, even if the window just moved.
    AXUIElementRef system = AXUIElementCreateSystemWide(), hit = NULL;
    AXUIElementCopyElementAtPosition(system, point.x, point.y, &hit);
    CFRelease(system);
    if (!hit) return;
    pid_t pid = 0;
    AXUIElementGetPid(hit, &pid);
    BOOL safe = pid == _pid && [axValue((__bridge id)hit, kAXSubroleAttribute) isEqual:@"AXAssistiveControlUI"];
    CFRelease(hit);
    if (!safe) return;
    ClickSequence click = {0};
    post(leftButtonEvent(&click, YES, point, 0, 0));
    post(leftButtonEvent(&click, NO, point, 0, 0));
}
@end
