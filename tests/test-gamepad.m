// Frame-by-frame regression tests. No controller, GUI, or privacy access required.
#import "../components/gamepad/Mapping.m"
#include <assert.h>

int main(int argc, const char **argv) {
    @autoreleasepool {
        assert(argc == 2);
        Mapper *m = [Mapper new];
        m.mapping = readMapping([NSString stringWithUTF8String:argv[1]]);
        assert(m.mapping.count == ButtonCount);
        NSMutableArray *events = [NSMutableArray array];
        __block CGPoint delta = {0};
        m.move = ^(CGPoint p) { delta = p; };
        m.emit = ^(NSString *action, BOOL down) {
            [events addObject:[action stringByAppendingString:down ? @"+" : @"-"]];
        };
        Frame idle = {0}, a = {.buttons = 1 << A}, menu = {.buttons = 1 << Menu};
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
        [m tick:trigger time:4.06];
        assert(events.count == 2 && [events[0] isEqual:@"scroll-up+"]);
        [m tick:idle time:4.07];
        trigger = (Frame){.triggers = {0, 1}};
        [m tick:trigger time:4.08];
        [m tick:trigger time:4.14];
        assert(events.count == 6 && [events[4] isEqual:@"scroll-down+"]);
        Frame axes = {.lx = 0.1, .ly = 0.05};
        [m tick:axes time:5];
        assert(delta.x == 0 && delta.y == 0);
        axes.rx = -1;
        axes.ry = 0.5;
        [m tick:axes time:6];
        assert(delta.x < -11 && delta.y < 0 && delta.y > -5);
    }
}
