// Exercise AppKit menu rendering in process without launching services.
#define main workbench_application_main
#import "../commands/menubar/Workbench.m"
#undef main
#include <assert.h>

int main(void) {
    @autoreleasepool {
        [NSApplication sharedApplication];
        Workbench *controller = [Workbench new];
        NSMenu *menu = [controller buildMenu];
        NSDictionary *sample = @{@"tailscale": @"已连接", @"mihomo": @"规则 · TUN 开",
                                 @"gamepad": @"未运行", @"emacs": @"运行中", @"ollama": @"未配置"};
        [controller setValue:sample forKey:@"states"];
        [controller render];
        [controller render];
        NSDictionary *rows = [controller valueForKey:@"rows"];
        assert(menu.numberOfItems == 10 && rows.count == 5);
        for (NSString *key in rows) {
            NSMenuItem *row = rows[key];
            assert(([row.title isEqual:[NSString stringWithFormat:@"%@   %@", row.representedObject, sample[key]]]));
            NSMutableArray *actions = [NSMutableArray new];
            for (NSMenuItem *item in row.submenu.itemArray) {
                if (item.isSeparatorItem) continue;
                assert([item.representedObject[0] isEqual:key]);
                assert(item.target == controller);
                [actions addObject:item.representedObject[1]];
            }
            NSArray *expected = @[@"open", @"start", @"stop", @"restart"];
            assert([actions isEqual:expected]);
        }
        NSMenu *vpn = [rows[@"tailscale"] submenu];
        assert(![vpn itemAtIndex:2].enabled && [vpn itemAtIndex:3].enabled);
        NSMenu *pad = [rows[@"gamepad"] submenu];
        assert([pad itemAtIndex:2].enabled && ![pad itemAtIndex:3].enabled);
        assert(![[rows[@"ollama"] submenu] itemAtIndex:4].enabled);
    }
}
