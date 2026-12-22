// Frame-by-frame regression tests. No controller, GUI, or privacy access required.
#import "../components/gamepad/Mapping.m"
#include <assert.h>

int main(int argc, const char **argv) {
    @autoreleasepool {
        assert(argc == 2);
        Mapper *m = [Mapper new];
        m.mapping = readMapping([NSString stringWithUTF8String:argv[1]]);
        assert(m.mapping.count == ButtonCount + 2);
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
            @"pageup+", @"pageup-", @"pagedown+", @"pagedown-"]]));
        [events removeAllObjects];
        __block CGPoint scroll = {0};
        m.scroll = ^(CGPoint p) { scroll.x += p.x; scroll.y += p.y; };
        Frame axes[] = {{.ly=1}, {.ly=-1}, {.lx=-1}, {.lx=1}};
        for (int i = 0; i < 4; i++) {
            scroll = CGPointZero;
            [m tick:axes[i] time:11];
            assert(scroll.x == -24 * axes[i].lx && scroll.y == 24 * axes[i].ly);
            [m tick:idle time:11.1];
        }
        assert(!events.count && !delta.x && !delta.y);
        scroll = CGPointZero;
        [m tick:(Frame){.lx=0.8, .ly=0.6, .rx=0.6, .ry=0.8} time:11.2];
        assert(scroll.x == -19 && scroll.y == 14 && delta.x == 11 && delta.y == -14);
        [m tick:idle time:11.3];
        // Even at shallow angles, both components survive over time.
        for (int degrees = 0; degrees < 360; degrees++) {
            double angle = degrees * M_PI / 180;
            CGPoint rest = {0}, total = {0};
            for (int i = 0; i < 60; i++) {
                CGPoint step = pointer(cos(angle), sin(angle), 1.5, &rest);
                total.x += step.x;
                total.y += step.y;
            }
            assert(hypot(total.x - 1080*cos(angle), total.y - 1080*sin(angle)) < 0.72);
        }
        CGPoint rest = {0};
        CGPoint baseline = {0};
        for (int i = 0; i < 60; i++)
            assert(pointer(0.22, 0, 1.5, &rest).x == pointer(0.22, 0, 1, &baseline).x);
        rest = CGPointZero;
        double slow = 0;
        for (int i = 0; i < 60; i++) slow += stick(0.2, 0, 12, &rest).x;
        assert(slow > 0 && slow < 15);
        assert(stick(0.1, 0.1, 12, &rest).x == 0 && !rest.x && !rest.y);
        NSMutableDictionary *pages = [m.mapping mutableCopy];
        pages[@"LeftStick"] = @"pages";
        m.mapping = pages;
        delta = CGPointZero;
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
        assert(delta.x == -16 && delta.y == -8);
        [m tick:pair time:15];
        assert(([events isEqual:@[@"click+", @"click-"]]));
        NSString *legacy = [[[NSString stringWithUTF8String:argv[1]] stringByDeletingLastPathComponent]
                            stringByAppendingPathComponent:@"desktop.json"];
        m.mapping = readMapping(legacy);
        assert(m.mapping.count == ButtonCount);
        m.paused = NO;
        [m tick:idle time:16];
        [m tick:(Frame){.lx=1} time:17];
        assert(delta.x == 12);
    }
}
