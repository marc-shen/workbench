// Frame-by-frame regression tests. No controller, GUI, or privacy access required.
#import "../components/gamepad/Mapping.m"
#include <assert.h>
#import <AppKit/AppKit.h>

static void checkClick(ClickSequence *seq, CGPoint point, double time, int count) {
    for (int down = 1; down >= 0; down--) {
        CGEventRef event = leftButtonEvent(seq, down, point, time + (down ? 0 : 0.04), 0.5);
        NSEvent *native = [NSEvent eventWithCGEvent:event];
        assert(native.type == (down ? NSEventTypeLeftMouseDown : NSEventTypeLeftMouseUp));
        assert(native.clickCount == count);
        CFRelease(event);
    }
}

int main(int argc, const char **argv) {
    @autoreleasepool {
        assert(argc == 2);
        ClickSequence sequence = {0};
        CGPoint word = CGPointMake(100, 150);
        checkClick(&sequence, word, 1, 1);
        checkClick(&sequence, CGPointMake(101, 151), 1.25, 2);
        checkClick(&sequence, word, 1.48, 3);
        checkClick(&sequence, word, 2.10, 1);
        checkClick(&sequence, CGPointMake(108, 150), 2.30, 1);
        trackClickMotion(&sequence, CGPointMake(120, 150));
        checkClick(&sequence, CGPointMake(108, 150), 2.50, 1);
        sequence.interrupted = YES;
        checkClick(&sequence, CGPointMake(108, 150), 2.70, 1);
        Mapper *m = [Mapper new];
        m.mapping = readMapping([NSString stringWithUTF8String:argv[1]]);
        assert(m.mapping.count == ButtonCount + 3);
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
        for (int i = 0; i < 2; i++) {
            [m tick:a time:1 + 0.15*i];
            [m tick:(Frame){.triggers={0,0.22}} time:1.03 + 0.15*i];
            [m tick:idle time:1.06 + 0.15*i];
        }
        assert(([events isEqual:@[@"click+", @"click-", @"click+", @"click-"]]));
        [events removeAllObjects];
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

        Frame keyboard = {.buttons = (1u << X) | (1u << Menu)};
        Frame modifier = {.buttons = 1u << X};
        [m tick:modifier time:3];
        [m tick:keyboard time:3.1];
        [m tick:keyboard time:3.5];
        [m tick:menu time:3.6];
        [m tick:idle time:3.7];
        [m tick:keyboard time:3.8];
        [m tick:modifier time:3.9];
        [m tick:idle time:4];
        assert(([events isEqual:@[@"keyboard-viewer+", @"keyboard-viewer+"]]));
        [events removeAllObjects];
        [m tick:menu time:4.1];
        [m tick:idle time:4.2];
        assert(([events isEqual:@[@"cmd+space+", @"cmd+space-"]]));
        [events removeAllObjects];

        NSArray *layout = @[[NSValue valueWithRect:NSMakeRect(0, 0, 38, 37)],
                            [NSValue valueWithRect:NSMakeRect(40, 0, 38, 37)],
                            [NSValue valueWithRect:NSMakeRect(10, 40, 38, 37)],
                            [NSValue valueWithRect:NSMakeRect(50, 40, 38, 37)],
                            [NSValue valueWithRect:NSMakeRect(0, 80, 160, 37)]];
        assert(nextKeyIndex(layout, 0, @"key-left") == 0);
        assert(nextKeyIndex(layout, 0, @"key-right") == 1);
        assert(nextKeyIndex(layout, 1, @"key-down") == 3);
        assert(nextKeyIndex(layout, 3, @"key-up") == 1);
        assert(nextKeyIndex(layout, 2, @"key-down") == 4);
        [m tick:keyboard time:4.3];
        assert(([events isEqual:@[@"keyboard-viewer+"]]));
        [events removeAllObjects];
        m.keyboardVisible = YES;
        [m tick:keyboard time:4.5];
        [m tick:modifier time:5.1];
        [m tick:idle time:5.2];
        assert(!events.count && m.ready);
        for (NSNumber *button in @[@(Up), @(Down), @(Left), @(Right), @(A), @(B)]) {
            Frame press = {.buttons = 1u << button.intValue};
            [m tick:press time:5];
            [m tick:press time:5.5];
            [m tick:idle time:6];
        }
        assert(([events isEqual:@[@"key-up+", @"key-up+", @"key-up-",
            @"key-down+", @"key-down+", @"key-down-", @"key-left+", @"key-left+", @"key-left-",
            @"key-right+", @"key-right+", @"key-right-", @"key-press+", @"key-press-",
            @"key-close+", @"key-close-"]]));
        [events removeAllObjects];
        [m tick:modifier time:6];
        assert(([events isEqual:@[@"backspace+"]]));
        [m tick:modifier time:6.2];
        [m tick:modifier time:6.41];
        [m tick:idle time:6.5];
        assert(([events isEqual:@[@"backspace+", @"backspace+", @"backspace-"]]));
        [events removeAllObjects];
        for (NSNumber *button in @[@(LSB), @(Y), @(Menu), @(View), @(LB), @(RB)]) {
            [m tick:(Frame){.buttons = 1u << button.intValue} time:7];
            [m tick:idle time:7.1];
        }
        assert(([events isEqual:@[@"key-caps+",@"key-caps-", @"space+",@"space-",
            @"enter+",@"enter-", @"key-input-source+",@"key-input-source-",
            @"key-chinese+",@"key-chinese-", @"key-english+",@"key-english-"]]));
        [events removeAllObjects];
        [m tick:(Frame){.buttons = (1u << X) | (1u << Up)} time:8];
        [m tick:idle time:8.1];
        assert(([events isEqual:@[@"backspace+",@"key-up+",@"backspace-",@"key-up-"]]));
        [events removeAllObjects];
        [m tick:(Frame){.lx=0.4} time:9];
        assert(!events.count);
        [m tick:(Frame){.lx=0.8} time:9.1];
        [m tick:(Frame){.lx=0.49} time:9.2];
        [m tick:(Frame){.lx=0.7} time:9.55];
        [m tick:(Frame){.ly=-0.7} time:9.6];
        [m tick:idle time:9.7];
        assert(([events isEqual:@[@"key-right+",@"key-right+",@"key-down+",@"key-right-",@"key-down-"]]));
        [events removeAllObjects];
        [m tick:(Frame){.triggers={1,0},.buttons=1u<<A} time:10];
        [m tick:(Frame){.triggers={1,0}} time:10.1];
        m.keyboardVisible = NO;
        [m tick:idle time:10.2];
        assert(([events isEqual:@[@"key-shift+",@"key-press+",@"key-press-",@"key-shift-"]]));
        [events removeAllObjects];
        Frame view = {.buttons = 1u << View};
        [m tick:view time:3.1];
        [m tick:view time:3.3];
        [m tick:view time:3.5];
        assert(([events isEqual:@[@"switch-hold+"]]));
        [m tick:(Frame){.buttons = view.buttons | (1u << Left)} time:3.6];
        [m tick:view time:3.7];
        [m tick:(Frame){.buttons = view.buttons | (1u << Right)} time:3.8];
        [m tick:view time:3.9];
        assert(([events isEqual:@[@"switch-hold+", @"switch-left+", @"switch-left-", @"switch-right+", @"switch-right-"]]));
        [m tick:idle time:4];
        assert(events.count == 6 && [events.lastObject isEqual:@"switch-hold-"]);
        [events removeAllObjects];
        [m tick:view time:4];
        [m tick:view time:4.2];
        [m reset];
        assert(([events isEqual:@[@"switch-hold+", @"switch-cancel+", @"switch-hold-"]]));
        [events removeAllObjects];
        [m tick:idle time:4];
        Frame home = {.home = YES};
        [m tick:home time:0];
        [m tick:idle time:0.16];
        assert(([events isEqual:@[@"launchpad+"]]));
        [events removeAllObjects];
        [m tick:home time:1];
        [m tick:home time:1.49];
        assert(!events.count);
        [m tick:home time:1.5];
        [m tick:(Frame){.home=YES,.buttons=1u << Left} time:1.6];
        [m tick:(Frame){.home=YES,.buttons=1u << Left} time:1.7];
        [m tick:(Frame){.home=YES,.buttons=1u << Right} time:1.8];
        [m tick:idle time:2];
        assert(([events isEqual:@[@"switch-hold+", @"switch-left+", @"switch-right+", @"switch-hold-"]]));
        [events removeAllObjects];
        [m tick:home time:2.1];
        [m tick:home time:2.7];
        [m reset];
        assert(([events isEqual:@[@"switch-hold+", @"switch-cancel+", @"switch-hold-"]]));
        [events removeAllObjects];
        [m tick:home time:3];
        [m tick:idle time:3.1];
        m.keyboardVisible = YES;
        [m tick:idle time:3.2];
        [m tick:home time:3.3];
        [m tick:idle time:3.4];
        m.keyboardVisible = NO;
        [m tick:idle time:3.5];
        assert(!events.count);
        Frame trigger = {.triggers = {0.3, 0}};
        [m tick:trigger time:4];
        [m tick:trigger time:5];
        [m tick:idle time:6];
        assert(([events isEqual:@[@"rightclick+", @"rightclick-"]]));
        [events removeAllObjects];

        __block BOOL inLaunchpad = YES;
        __block int checks = 0;
        m.launchpadVisible = ^BOOL{ checks++; return inLaunchpad; };
        for (int i = Up; i <= Right; i++) {
            Frame direction = {.buttons = 1u << i};
            inLaunchpad = YES;
            [m tick:direction time:6];
            inLaunchpad = NO; // Closing while held must not leak a keypress.
            [m tick:direction time:6.6];
            [m tick:idle time:6.7];
            assert(!events.count);
        }
        assert(checks == 4);
        NSArray *plain = @[@"up", @"down", @"left", @"right"];
        NSArray *media = @[@"volume-up", @"volume-down", @"previous", @"next"];
        NSArray *display = @[@"brightness-up", @"brightness-down", @"pause", @"play"];
        NSArray *browser = @[@"cmd+shift+[", @"cmd+shift+]", @"cmd+[", @"cmd+]"];
        for (int layer = 0; layer < 4; layer++) {
            inLaunchpad = layer != 0;
            unsigned modifier = (layer & 1 ? 1u << X : 0) | (layer & 2 ? 1u << Y : 0);
            for (int i = Up; i <= Right; i++) {
                NSString *action = (@[plain, media, display, browser])[layer][i-Up];
                [m tick:(Frame){.buttons = modifier} time:7];
                assert(!events.count);
                Frame chord = {.buttons = modifier | (1u << i)};
                [m tick:chord time:7.1];
                [m tick:chord time:7.6];
                assert(events.count == ((layer == 1 || layer == 2) && i <= Down ? 2 : 1));
                assert([events[0] isEqual:[action stringByAppendingString:@"+"]]);
                [m tick:(Frame){.buttons = 1u << i} time:8];
                [m tick:idle time:9];
                assert(events.count == ((layer == 1 || layer == 2) && i <= Down ? 3 : 2));
                assert([events.lastObject isEqual:[action stringByAppendingString:@"-"]]);
                [events removeAllObjects];
            }
        }
        assert(checks == 8); // Modifier combinations do not query Dock.
        m.launchpadVisible = nil;
        for (NSNumber *button in @[@(A), @(B), @(View), @(LB), @(RB)]) {
            Frame pressed = {.buttons = 1u << button.intValue};
            [m tick:pressed time:10];
            [m tick:pressed time:10.05];
            [m tick:idle time:10.08];
        }
        assert(([events isEqual:@[@"enter+", @"enter-", @"escape+", @"escape-", @"cmd+tab+", @"cmd+tab-",
            @"pageup+", @"pageup-", @"pagedown+", @"pagedown-"]]));
        [events removeAllObjects];
        __block CGPoint scroll = {0};
        m.scroll = ^(CGPoint p) { scroll.x += p.x; scroll.y += p.y; };
        Frame x = {.buttons = 1u << X};
        assert([keys()[@"cmd+c"] intValue] == kVK_ANSI_C && keys()[@"cmd+c"]);
        assert([keys()[@"cmd+v"] intValue] == kVK_ANSI_V);
        assert([keys()[@"cmd+w"] intValue] == kVK_ANSI_W);
        for (NSNumber *button in @[@(LB), @(RB), @(View)]) {
            Frame mod = x;
            Frame key = {.buttons = 1u << button.intValue};
            Frame chord = {.buttons = mod.buttons | key.buttons};
            for (int liftModFirst = 0; liftModFirst <= 1; liftModFirst++) {
                [m tick:mod time:10];
                [m tick:chord time:10.1];
                [m tick:chord time:11];
                [m tick:liftModFirst ? key : mod time:11.1];
                [m tick:idle time:11.2];
            }
        }
        assert(([events isEqual:@[@"cmd+c+", @"cmd+c-", @"cmd+c+", @"cmd+c-",
            @"cmd+v+", @"cmd+v-", @"cmd+v+", @"cmd+v-",
            @"cmd+w+", @"cmd+w-", @"cmd+w+", @"cmd+w-"]]));
        [events removeAllObjects];
        Frame quitChord = {.buttons = (1u << Y) | (1u << View)};
        for (int releaseY = 0; releaseY <= 1; releaseY++) {
            [m tick:quitChord time:10];
            [m tick:quitChord time:10.99];
            [m tick:releaseY ? view : (Frame){.buttons=1u << Y} time:10.995];
            [m tick:idle time:11.1];
            assert(!events.count);
        }
        [m tick:quitChord time:12];
        [m tick:quitChord time:12.99];
        assert(!events.count);
        [m tick:quitChord time:13];
        assert(([events isEqual:@[@"cmd+q+", @"cmd+q-"]]));
        [m tick:quitChord time:14];
        [m tick:idle time:14.1];
        assert(events.count == 2);
        [events removeAllObjects];
        [m tick:view time:15];
        [m tick:quitChord time:15.03];
        [m tick:idle time:15.07];
        assert(([events isEqual:@[@"cmd+tab+", @"cmd+tab-"]]));
        [events removeAllObjects];
        Frame l3 = {.buttons = 1u << LSB};
        Frame toggle = {.buttons = x.buttons | l3.buttons, .rx = 1, .ly = 0.4};
        assert(!m.slowPointer);
        [m tick:x time:10.1];
        [m tick:toggle time:10.2];
        [m tick:toggle time:10.5];
        assert(m.slowPointer && delta.x == 12 && !scroll.y && !events.count);
        [m tick:l3 time:10.6];
        [m tick:idle time:10.7];
        assert(!events.count && m.slowPointer);
        [m reset];
        [m tick:toggle time:10.71];
        assert(m.slowPointer && !m.ready);
        [m tick:idle time:10.72];
        delta = CGPointZero;
        [m tick:(Frame){.rx=0.14} time:10.73];
        assert(!delta.x && !delta.y);
        [m tick:toggle time:10.8];
        assert(!m.slowPointer && delta.x == 30 && !scroll.y && !events.count);
        [m tick:x time:10.81];
        [m tick:idle time:10.82];
        [m tick:l3 time:10.9];
        [m tick:idle time:10.95];
        assert(([events isEqual:@[@"rightclick+", @"rightclick-"]]));
        [events removeAllObjects];
        delta = CGPointZero;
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
        assert(scroll.x == -19 && scroll.y == 14 && delta.x == 18 && delta.y == -24);
        [m tick:idle time:11.3];
        // Test the actual CGEvent fields without posting to the desktop.
        for (int y = 0; y <= 10; y += 10) {
            CGEventRef edge = pointerEvent(CGPointMake(200, y - 30), CGPointMake(0, -30),
                                           CGRectMake(0, 0, 2560, 1440), NO);
            assert(edge && CGEventGetLocation(edge).y == 0);
            assert(CGEventGetIntegerValueField(edge, kCGMouseEventDeltaY) == -30);
            CFRelease(edge);
        }
        CGEventRef secondary = pointerEvent(CGPointMake(-1200, 450), CGPointMake(3, -8),
                                            CGRectMake(-1512, 458, 1512, 982), YES);
        assert(CGEventGetLocation(secondary).y == 458 && CGEventGetLocation(secondary).x == -1200);
        assert(CGEventGetType(secondary) == kCGEventLeftMouseDragged);
        assert(CGEventGetIntegerValueField(secondary, kCGMouseEventDeltaX) == 3);
        CFRelease(secondary);
        CGEventRef cross = pointerEvent(CGPointMake(-12, 500), CGPointMake(-20, 0), CGRectZero, NO);
        assert(CGEventGetLocation(cross).x == -12);
        CFRelease(cross);
        // Even at shallow angles, both components survive over time.
        for (int degrees = 0; degrees < 360; degrees++) {
            double angle = degrees * M_PI / 180;
            CGPoint rest = {0}, total = {0};
            for (int i = 0; i < 60; i++) {
                CGPoint step = stick(cos(angle), sin(angle), 30, 1.5, &rest);
                total.x += step.x;
                total.y += step.y;
            }
            assert(hypot(total.x - 1800*cos(angle), total.y - 1800*sin(angle)) < 0.72);
        }
        CGPoint rest = {0};
        for (int n = 1; n <= 10; n++) {
            double displacement = 0;
            rest = CGPointZero;
            for (int i = 0; i < 60; i++)
                displacement += stick(0.15 + 0.085*n, 0, 12, 1, &rest).x;
            assert(displacement == 72*n);
        }
        assert(stick(0.1, 0.1, 12, 1, &rest).x == 0 && !rest.x && !rest.y);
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
        assert(delta.x == -27 && delta.y == -13);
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
