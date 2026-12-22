// Frame-by-frame regression tests. No controller, GUI, or privacy access required.
#import "../components/gamepad/Mapping.m"
#include <assert.h>

int main(int argc, const char **argv) {
    @autoreleasepool {
        assert(argc == 2);
        Mapper *m = [Mapper new];
        m.mapping = readMapping([NSString stringWithUTF8String:argv[1]]);
        assert(m.mapping.count == ButtonCount + 1);
        NSMutableArray *events = [NSMutableArray array];
        __block CGPoint delta = {0};
        m.move = ^(CGPoint p) { delta = p; };
        m.emit = ^(NSString *action, BOOL down) {
            [events addObject:[action stringByAppendingString:down ? @"+" : @"-"]];
        };
        Frame idle = {0}, a = {.triggers = {0, 1}}, menu = {.buttons = 1 << Menu};
        Frame pair = {.buttons = (1 << View) | (1 << Menu)};
        [m tick:a time:0];
        assert(!events.count); // Never click on reconnect while held.
        [m tick:idle time:0];
        [m tick:a time:0];
        [m tick:a time:1];
        assert(events.count == 1 && [events[0] isEqual:@"click+"]);
        [m reset];
        assert(events.count == 2 && [events[1] isEqual:@"click-"]);
        [events removeAllObjects];

        [m tick:idle time:1];
        [m tick:menu time:1];
        [m tick:pair time:1];
        [m tick:pair time:2];
        [m tick:menu time:2];
        [m tick:idle time:2];
        [m tick:a time:2];
        assert(m.paused && !events.count);
        [m tick:pair time:3];
        [m tick:idle time:3];
        assert(!m.paused && !events.count);
        [m tick:menu time:3];
        assert(!events.count);
        [m tick:idle time:3];
        assert(events.count == 2 && [events[0] isEqual:@"cmd+space+"]);
        [events removeAllObjects];

        Frame trigger = {.triggers = {0.3, 0}};
        [m tick:trigger time:4];
        [m tick:trigger time:5];
        [m tick:idle time:6];
        assert(([events isEqual:@[@"rightclick+", @"rightclick-"]]));
        [events removeAllObjects];

        NSArray *plain = @[@"up", @"down", @"left", @"right"];
        NSArray *media = @[@"volume-up", @"volume-down", @"previous", @"next"];
        NSArray *display = @[@"brightness-up", @"brightness-down", @"pause", @"play"];
        for (int layer = 0; layer < 3; layer++) {
            unsigned modifier = layer == 1 ? 1u << X : layer == 2 ? 1u << Y : 0;
            for (int i = Up; i <= Right; i++) {
                NSString *action = (@[plain, media, display])[layer][i-Up];
                [m tick:(Frame){.buttons = modifier} time:7];
                assert(!events.count);
                Frame chord = {.buttons = modifier | (1u << i)};
                [m tick:chord time:7.1];
                [m tick:chord time:7.6];
                assert(events.count == (layer && i <= Down ? 2 : 1));
                assert([events[0] isEqual:[action stringByAppendingString:@"+"]]);
                [m tick:(Frame){.buttons = 1u << i} time:8];
                [m tick:idle time:9];
                assert(events.count == (layer && i <= Down ? 3 : 2));
                assert([events.lastObject isEqual:[action stringByAppendingString:@"-"]]);
                [events removeAllObjects];
            }
        }
        for (NSNumber *button in @[@(A), @(B), @(View), @(LB), @(RB)]) {
            Frame pressed = {.buttons = 1u << button.intValue};
            [m tick:pressed time:10];
            [m tick:pressed time:10.3];
            [m tick:idle time:11];
        }
        assert(([events isEqual:@[@"enter+", @"enter-", @"escape+", @"escape-", @"cmd+tab+", @"cmd+tab-",
            @"scroll-up+", @"scroll-up+", @"scroll-up-", @"scroll-down+", @"scroll-down+", @"scroll-down-"]]));
        [events removeAllObjects];
        Frame axes[] = {{.ly=1}, {.ly=-1}, {.lx=-1}, {.lx=1}};
        for (int i = 0; i < 4; i++) {
            [m tick:axes[i] time:12];
            [m tick:axes[i] time:12.1];
            [m tick:idle time:13];
        }
        assert(([events isEqual:@[@"pageup+", @"pageup-", @"pagedown+", @"pagedown-",
                                  @"page-left+", @"page-left-", @"page-right+", @"page-right-"]]));
        assert(delta.x == 0 && delta.y == 0);
        [events removeAllObjects];
        [m tick:(Frame){.rx=-1, .ry=0.5, .triggers={0,1}} time:14];
        assert(delta.x < -11 && delta.y < 0 && delta.y > -5);
        [m tick:pair time:15];
        assert(([events isEqual:@[@"click+", @"click-"]]));
        NSString *legacy = [[[NSString stringWithUTF8String:argv[1]] stringByDeletingLastPathComponent]
                            stringByAppendingPathComponent:@"desktop.json"];
        m.mapping = readMapping(legacy);
        assert(m.mapping.count == ButtonCount);
        m.paused = NO;
        [m tick:idle time:16];
        [m tick:(Frame){.lx=1} time:17];
        assert(delta.x > 11);
    }
}
