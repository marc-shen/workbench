// Exercise AppKit menu rendering in process without launching services.
#define main workbench_application_main
#import "../commands/menubar/Workbench.m"
#undef main
#include <assert.h>

// No real windows or upgrade commands during tests.
@interface UpdateWorkspace : NSObject
@property BOOL installed, launchError;
@property NSWorkspaceOpenConfiguration *config;
@property NSArray *terminalURLs;
@end

@implementation UpdateWorkspace
- (NSURL *)URLForApplicationWithBundleIdentifier:(NSString *)identifier {
    if ([identifier isEqual:@"com.github.wez.wezterm"])
        return self.installed ? [NSURL fileURLWithPath:@"/WezTerm.app"] : nil;
    assert([identifier isEqual:@"com.apple.Terminal"]);
    return [NSURL fileURLWithPath:@"/Terminal.app"];
}
- (void)openApplicationAtURL:(NSURL *)url configuration:(NSWorkspaceOpenConfiguration *)config
           completionHandler:(void (^)(NSRunningApplication *, NSError *))completion {
    assert([url.lastPathComponent isEqual:@"WezTerm.app"]);
    self.config = config;
    completion(nil, self.launchError ? [NSError errorWithDomain:@"test" code:1 userInfo:nil] : nil);
}
- (void)openURLs:(NSArray *)urls withApplicationAtURL:(NSURL *)url
   configuration:(__unused NSWorkspaceOpenConfiguration *)config
   completionHandler:(void (^)(NSRunningApplication *, NSError *))completion {
    assert([url.lastPathComponent isEqual:@"Terminal.app"] && !self.terminalURLs);
    self.terminalURLs = urls;
    completion(nil, nil);
}
@end

static void testUpdateTerminal(void) {
    NSURL *script = [NSURL fileURLWithPath:@"/WB user's space/$test.command"];
    for (int mode = 0; mode < 3; mode++) {
        UpdateWorkspace *workspace = [UpdateWorkspace new];
        workspace.installed = mode != 0;
        workspace.launchError = mode == 2;
        openUpdate((NSWorkspace *)workspace, script, ^{ assert(false); });
        if (workspace.launchError)
            [NSRunLoop.mainRunLoop runUntilDate:[NSDate dateWithTimeIntervalSinceNow:0.1]];
        if (workspace.installed) {
            NSArray *args = workspace.config.arguments;
            assert(workspace.config.createsNewApplicationInstance && [args.firstObject isEqual:@"start"]);
            assert([args.lastObject isEqual:script.path]);
            assert(![args[args.count - 3] containsString:script.path]);
        } else assert(!workspace.config);
        if (mode == 1) assert(!workspace.terminalURLs);
        else assert([workspace.terminalURLs isEqual:@[script]]);
    }
}

int main(int argc, const char *argv[]) {
    @autoreleasepool {
        assert(argc == 2);
        NSURL *file = [NSURL fileURLWithPath:[NSString stringWithUTF8String:argv[1]]];
        NSArray *catalog = [NSArray arrayWithContentsOfURL:file error:nil];
        assert(catalog.count);
        [NSApplication sharedApplication];
        testUpdateTerminal();
        PermissionRecovery *recovery = [PermissionRecovery new];
        NSDictionary *denied = @{@"pid": @1, @"state": @"需要辅助功能权限"};
        NSDictionary *stale = @{@"pid": @1, @"state": @"辅助功能已开启，键鼠事件仍被拒绝"};
        NSDictionary *relaunched = @{@"pid": @2, @"state": stale[@"state"]};
        NSDictionary *ready = @{@"pid": @2, @"state": @"等待 Xbox 手柄"};
        assert(![recovery shouldRestart:denied]);
        assert(![recovery shouldRestart:denied]);
        assert(![recovery shouldRestart:stale]);
        assert(![recovery shouldRestart:nil]);
        assert(![recovery shouldRestart:stale]);
        assert(![recovery shouldRestart:relaunched]);
        assert([recovery shouldRestart:relaunched]);
        assert(![recovery shouldRestart:nil]);
        for (int i = 0; i < 10; i++) assert(![recovery shouldRestart:stale]);
        assert(![recovery shouldRestart:ready]);
        assert(!recovery.attempted);
        assert(![recovery shouldRestart:stale]);
        assert(![recovery shouldRestart:ready]);
        Workbench *controller = [Workbench new];
        NSMenu *menu = [controller buildMenuWithUpdates:catalog];
        NSDictionary *sample = @{@"tailscale": @"已连接", @"mihomo": @"规则 · TUN 开",
                                 @"crossdesk": @"运行中", @"gamepad": @"未运行", @"emacs": @"运行中", @"ollama": @"未配置"};
        [controller setValue:sample forKey:@"states"];
        [controller render];
        [controller render];
        NSDictionary *rows = [controller valueForKey:@"rows"];
        assert(menu.numberOfItems == 13 && rows.count == 6);
        NSMenu *updates = [menu itemWithTitle:@"更新与升级"].submenu;
        assert(updates && [[updates itemAtIndex:0].toolTip isEqual:@"wb system update"]);
        assert([[updates itemAtIndex:1].toolTip isEqual:@"wb system upgrade --plan"]);
        assert([[updates itemAtIndex:2].toolTip isEqual:@"wb system upgrade"]);
        assert([[updates itemAtIndex:3].toolTip isEqual:@"wb system upgrade all --plan"]);
        assert([[updates itemAtIndex:4].toolTip isEqual:@"wb system upgrade all"]);
        assert([[[updates itemAtIndex:4] representedObject][@"warning"] containsString:@"Ollama"]);
        for (NSDictionary *component in catalog) {
            NSMenu *group = [component[@"group"] length] ? [updates itemWithTitle:component[@"group"]].submenu : updates;
            NSMenu *section = [component[@"name"] isEqual:@"system"] ? group : [group itemWithTitle:component[@"title"]].submenu;
            for (NSDictionary *entry in component[@"entries"]) {
                NSMenuItem *item = [section itemWithTitle:entry[@"title"]];
                assert(item.action == @selector(runUpdate:) && item.target == controller);
                assert([item.representedObject[@"args"] isEqual:entry[@"args"]]);
                NSMenuItem *row = rows[component[@"name"]];
                if (row) {
                    NSMenuItem *shortcut = [row.submenu itemWithTitle:entry[@"title"]];
                    assert(shortcut.enabled && shortcut.action == item.action);
                    assert([shortcut.representedObject isEqual:item.representedObject]);
                }
            }
        }
        for (NSString *key in rows) {
            NSMenuItem *row = rows[key];
            assert(([row.title isEqual:[NSString stringWithFormat:@"%@   %@", row.representedObject, sample[key]]]));
            NSMutableArray *actions = [NSMutableArray new];
            for (NSMenuItem *item in row.submenu.itemArray) {
                if (item.isSeparatorItem || item.action == @selector(runUpdate:)) continue;
                if (item.hasSubmenu) {
                    assert([key isEqual:@"gamepad"] && item.action != @selector(control:) && item.target != controller);
                    [actions addObject:@"controls"];
                    continue;
                }
                assert([item.representedObject[0] isEqual:key]);
                assert(item.target == controller);
                [actions addObject:item.representedObject[1]];
            }
            NSArray *expected = [key isEqual:@"crossdesk"] ? @[@"open", @"restart"] : @[@"open", @"start", @"stop", @"restart"];
            if ([key isEqual:@"gamepad"]) expected = @[@"controls", @"start", @"stop", @"restart"];
            assert([actions isEqual:expected]);
        }
        NSMenu *vpn = [rows[@"tailscale"] submenu];
        assert(![vpn itemAtIndex:2].enabled && [vpn itemAtIndex:3].enabled);
        NSMenu *pad = [rows[@"gamepad"] submenu];
        assert([pad itemAtIndex:2].enabled && ![pad itemAtIndex:3].enabled);
        NSMenuItem *parent = [pad itemWithTitle:@"打开手柄控制菜单"];
        NSMenu *controls = parent.submenu;
        assert(parent.enabled && controls.supermenu == pad && !controls.autoenablesItems);
        assert(![controls itemAtIndex:2].enabled);
        assert([[[controls itemWithTitle:@"编辑按键映射…"] representedObject][1] isEqual:@"edit"]);
        assert([[[controls itemWithTitle:@"重新载入映射"] representedObject][1] isEqual:@"restart"]);
        assert([[[controls itemWithTitle:@"退出 Workbench Gamepad"] representedObject][1] isEqual:@"stop"]);
        for (NSString *state in @[@"等待 Xbox 手柄", @"已暂停", @"遥控中", @"需要辅助功能权限"]) {
            [controller setValue:state forKey:@"gamepadState"];
            [controller render];
            assert(parent.submenu == controls && parent.action != @selector(control:) && parent.target != controller);
            assert([[controls itemAtIndex:0].title isEqual:state]);
            BOOL deniedState = [state isEqual:@"需要辅助功能权限"];
            NSMenuItem *pause = [controls itemAtIndex:2];
            assert([controls itemAtIndex:1].hidden == !deniedState);
            assert(pause.enabled == !deniedState && pause.target == controller);
            assert([pause.representedObject[1] isEqual:[state isEqual:@"已暂停"] ? @"resume" : @"pause"]);
        }
        assert(![[rows[@"ollama"] submenu] itemAtIndex:4].enabled);
        assert([menu itemWithTitle:@"权限与后台管理…"].action == @selector(showManagement));
        ManagementWindow *window = [ManagementWindow new];
        NSDictionary *on = @{@"status": @"运行中", @"login": @"enabled", @"loginText": @"已开启"};
        NSDictionary *off = @{@"status": @"未运行", @"login": @"disabled", @"loginText": @"已关闭"};
        NSDictionary *other = @{@"status": @"未知", @"login": @"external", @"loginText": @"其他配置"};
        NSDictionary *services = @{@"menubar": on, @"gamepad": off, @"emacs": other, @"ollama": on,
                                    @"mihomo": @{@"status": @"未安装", @"tasks": @{}}};
        NSDictionary *stopped = @{@"code": @"stopped", @"title": @"尚未检测", @"hint": @"手柄", @"action": @"start", @"button": @"启动并检测"};
        [window renderReport:@{@"services": services, @"permissions": @{@"input": stopped, @"pending": @YES}}];
        assert(!window.inputButton.hidden && [window.inputButton.identifier isEqual:@"start"]);
        assert(window.switches[@"menubar"].state == NSControlStateValueOn);
        assert(window.switches[@"gamepad"].state == NSControlStateValueOff);
        assert(!window.switches[@"emacs"].enabled);
        NSDictionary *access = @{@"code": @"ready", @"title": @"键鼠事件可用", @"hint": @"可用"};
        [window renderReport:@{@"services": services, @"permissions": @{@"input": access, @"pending": @NO}}];
        assert(window.inputButton.hidden && [window.inputTitle.stringValue isEqual:@"键鼠事件可用"]);
    }
}
