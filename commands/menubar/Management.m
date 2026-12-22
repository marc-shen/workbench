// Included by Workbench.m. All checks and actions run in the same backend as wb.
// Never ask AppKit for the menu process's own Accessibility permission.
@interface ManagementWindow : NSObject
@property NSWindow *window;
@property NSTextField *subtitle, *inputTitle, *hint, *network, *tasks, *feedback;
@property NSButton *inputButton, *refreshButton, *done;
@property NSMutableDictionary<NSString *, NSTextField *> *statuses;
@property NSMutableDictionary<NSString *, NSSwitch *> *switches;
@property BOOL busy, reading, again;
@end

@implementation ManagementWindow

- (NSTextField *)label:(NSString *)text frame:(NSRect)rect size:(CGFloat)size bold:(BOOL)bold {
    NSTextField *field = [NSTextField labelWithString:text];
    field.frame = rect;
    field.font = [NSFont systemFontOfSize:size weight:bold ? NSFontWeightSemibold : NSFontWeightRegular];
    field.textColor = bold ? NSColor.labelColor : NSColor.secondaryLabelColor;
    field.lineBreakMode = NSLineBreakByTruncatingTail;
    [_window.contentView addSubview:field];
    return field;
}

- (NSButton *)button:(NSString *)title action:(SEL)selector frame:(NSRect)frame {
    NSButton *button = [NSButton buttonWithTitle:title target:self action:selector];
    button.frame = frame;
    [_window.contentView addSubview:button];
    return button;
}

- (void)separator:(CGFloat)y {
    NSBox *rule = [[NSBox alloc] initWithFrame:NSMakeRect(24, y, 512, 1)];
    rule.boxType = NSBoxSeparator;
    [_window.contentView addSubview:rule];
}

- (instancetype)init {
    if (!(self = [super init])) return nil;
    _window = [[NSWindow alloc] initWithContentRect:NSMakeRect(0, 0, 560, 552)
        styleMask:NSWindowStyleMaskTitled | NSWindowStyleMaskClosable
        backing:NSBackingStoreBuffered defer:NO];
    _window.releasedWhenClosed = NO;
    _window.title = @"Workbench";
    [_window center];
    [self label:@"权限与后台管理" frame:NSMakeRect(24, 498, 510, 30) size:21 bold:YES];
    _subtitle = [self label:@"正在检测…" frame:NSMakeRect(24, 472, 510, 22) size:13 bold:NO];
    [self separator:460];
    [self label:@"1   手柄辅助功能" frame:NSMakeRect(24, 418, 151, 23) size:14 bold:YES];
    _inputTitle = [self label:@"" frame:NSMakeRect(177, 418, 203, 22) size:13 bold:NO];
    _inputButton = [self button:@"" action:@selector(handleInput:) frame:NSMakeRect(389, 413, 153, 32)];
    _inputButton.hidden = YES;
    _hint = [self label:@"" frame:NSMakeRect(24, 369, 510, 43) size:13 bold:NO];
    _hint.lineBreakMode = NSLineBreakByWordWrapping;
    _hint.maximumNumberOfLines = 2;
    [self separator:362];
    [self label:@"2   登录时启动" frame:NSMakeRect(24, 324, 330, 22) size:14 bold:YES];
    [self label:@"下次登录生效，保留当前进程。关闭后仍可手动启动。" frame:NSMakeRect(24, 301, 510, 21) size:12 bold:NO];
    _statuses = [NSMutableDictionary dictionary];
    _switches = [NSMutableDictionary dictionary];
    NSDictionary *names = @{@"menubar": @"WB 菜单栏", @"gamepad": @"Xbox 手柄", @"emacs": @"Emacs", @"ollama": @"Ollama"};
    NSDictionary *icons = @{@"menubar": @"menubar.rectangle", @"gamepad": @"gamecontroller", @"emacs": @"square.and.pencil", @"ollama": @"cpu"};
    int y = 264;
    for (NSString *key in @[@"menubar", @"gamepad", @"emacs", @"ollama"]) {
        NSImageView *icon = [[NSImageView alloc] initWithFrame:NSMakeRect(27, y + 2, 18, 18)];
        icon.image = [NSImage imageWithSystemSymbolName:icons[key] accessibilityDescription:nil];
        icon.contentTintColor = NSColor.secondaryLabelColor;
        [_window.contentView addSubview:icon];
        [self label:names[key] frame:NSMakeRect(52, y, 120, 21) size:13 bold:YES];
        _statuses[key] = [self label:@"" frame:NSMakeRect(177, y, 295, 21) size:13 bold:NO];
        NSSwitch *toggle = [[NSSwitch alloc] initWithFrame:NSMakeRect(492, y, 42, 24)];
        toggle.identifier = key;
        toggle.target = self;
        toggle.action = @selector(toggleLogin:);
        toggle.enabled = NO;
        [toggle setAccessibilityLabel:[names[key] stringByAppendingString:@"登录时启动"]];
        [_window.contentView addSubview:toggle];
        _switches[key] = toggle;
        y -= 34;
    }
    [self separator:149];
    [self label:@"Mihomo 系统服务" frame:NSMakeRect(24, 113, 151, 22) size:14 bold:YES];
    _network = [self label:@"" frame:NSMakeRect(177, 113, 355, 22) size:13 bold:NO];
    _tasks = [self label:@"" frame:NSMakeRect(24, 68, 510, 42) size:12 bold:NO];
    _tasks.lineBreakMode = NSLineBreakByWordWrapping;
    _tasks.maximumNumberOfLines = 2;
    [self separator:64];
    _feedback = [self label:@"" frame:NSMakeRect(24, 18, 290, 26) size:12 bold:NO];
    _refreshButton = [self button:@"重新检测" action:@selector(refresh) frame:NSMakeRect(318, 14, 119, 33)];
    _done = [self button:@"稍后设置" action:@selector(close) frame:NSMakeRect(436, 14, 106, 33)];
    _done.keyEquivalent = @"\r";
    return self;
}

- (void)close {
    [_window close];
}

- (void)renderReport:(NSDictionary *)report {
    NSDictionary *rows = report[@"services"];
    NSDictionary *input = report[@"permissions"][@"input"];
    BOOL pending = [report[@"permissions"][@"pending"] boolValue];
    _done.title = pending ? @"稍后设置" : @"完成";
    _subtitle.stringValue = pending
        ? @"还有项目待确认。可以随时关闭窗口，稍后继续。"
        : @"WB 自身权限检查通过。登录启动可按需选择。";
    _inputTitle.stringValue = input[@"title"];
    _inputTitle.textColor = [input[@"code"] isEqual:@"ready"]
        ? [NSColor colorWithName:nil dynamicProvider:^NSColor *(NSAppearance *appearance) {
            BOOL dark = [[appearance bestMatchFromAppearancesWithNames:@[NSAppearanceNameAqua, NSAppearanceNameDarkAqua]]
                         isEqual:NSAppearanceNameDarkAqua];
            return dark ? NSColor.systemGreenColor : [NSColor colorWithSRGBRed:0.05 green:0.45 blue:0.24 alpha:1];
        }] : NSColor.labelColor;
    _hint.stringValue = input[@"hint"];
    _inputButton.hidden = !input[@"action"];
    _inputButton.identifier = input[@"action"];
    _inputButton.title = input[@"button"] ?: @"";
    for (NSString *key in _switches) {
        NSDictionary *row = rows[key];
        NSSwitch *toggle = _switches[key];
        toggle.enabled = [@[@"enabled", @"disabled"] containsObject:row[@"login"]];
        toggle.state = [row[@"login"] isEqual:@"enabled"] ? NSControlStateValueOn : NSControlStateValueOff;
        _statuses[key].stringValue = [NSString stringWithFormat:@"%@  ·  自启%@", row[@"status"], row[@"loginText"]];
    }
    NSString *system = report[@"permissions"][@"system"];
    NSString *status = [system isEqual:@"已安装"] ? rows[@"mihomo"][@"status"] : system;
    _network.stringValue = [NSString stringWithFormat:@"%@  ·  启停时在终端验证管理员权限", status];
    NSDictionary *tasks = rows[@"mihomo"][@"tasks"];
    _tasks.stringValue = [NSString stringWithFormat:@"局域网监听 %@    Tailnet 维护 %@    订阅更新 %@",
                         tasks[@"lan"][@"status"], tasks[@"tailnet"][@"status"], tasks[@"subscription"][@"status"]];
}

- (void)refresh {
    if (_busy || !_window.visible) return;
    if (_reading) { _again = YES; return; }
    _reading = YES;
    _refreshButton.enabled = NO;
    dispatch_async(dispatch_get_global_queue(QOS_CLASS_USER_INITIATED, 0), ^{
        NSData *data = invoke(@[@"center"]);
        NSDictionary *report = data ? [NSJSONSerialization JSONObjectWithData:data options:0 error:nil] : nil;
        dispatch_async(dispatch_get_main_queue(), ^{
            self->_reading = NO;
            self->_refreshButton.enabled = YES;
            if (self->_busy) return;
            if ([report isKindOfClass:NSDictionary.class] && [report[@"permissions"][@"input"] isKindOfClass:NSDictionary.class] &&
                [report[@"services"] isKindOfClass:NSDictionary.class]) {
                [self renderReport:report];
            } else {
                self->_subtitle.stringValue = @"检测失败，请重新检测或运行 wb permissions status。";
                self->_inputTitle.stringValue = @"待检查";
                self->_inputButton.hidden = YES;
                for (NSSwitch *toggle in self->_switches.allValues) toggle.enabled = NO;
            }
            if (self->_again) { self->_again = NO; [self refresh]; }
        });
    });
}

- (void)show {
    _feedback.stringValue = @"";
    [NSApp activateIgnoringOtherApps:YES];
    [_window makeKeyAndOrderFront:nil];
    [self refresh];
}

- (void)run:(NSString *)action service:(NSString *)key {
    if (_busy) return;
    _busy = YES;
    _feedback.stringValue = @"正在处理…";
    _refreshButton.enabled = NO;
    for (NSSwitch *toggle in _switches.allValues) toggle.enabled = NO;
    _inputButton.enabled = NO;
    dispatch_async(dispatch_get_global_queue(QOS_CLASS_USER_INITIATED, 0), ^{
        BOOL ok = invoke(@[@"control", key, action]) != nil;
        dispatch_async(dispatch_get_main_queue(), ^{
            self->_busy = NO;
            self->_inputButton.enabled = YES;
            self->_feedback.stringValue = !ok ? @"操作未完成，请检查是否有 WB 任务在运行。" :
                [@[@"enable", @"disable"] containsObject:action] ? @"登录启动设置已保存。" : @"请按上方提示操作。";
            [self refresh];
        });
    });
}

- (void)handleInput:(NSButton *)button {
    [self run:button.identifier service:@"gamepad"];
}

- (void)toggleLogin:(NSSwitch *)sender {
    [self run:sender.state == NSControlStateValueOn ? @"enable" : @"disable" service:sender.identifier];
}
@end
