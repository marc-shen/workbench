// Inspect the native events without posting shortcuts or clicks to the user's desktop.
#import <Cocoa/Cocoa.h>
#import <assert.h>

static CGEventFlags mockHardware;
static CGEventRef events[16];
static int count;

static void capture(CGEventTapLocation location, CGEventRef event) {
    assert(location == kCGSessionEventTap && count < 16);
    events[count++] = CGEventCreateCopy(event);
}

static CGEventRef staleMouse(CGEventSourceRef source, CGEventType type, CGPoint point, CGMouseButton button) {
    CGEventRef event = CGEventCreateMouseEvent(source, type, point, button);
    CGEventSetFlags(event, kCGEventFlagMaskCommand);
    return event;
}

#define CGEventPost capture
#define CGEventSourceFlagsState(state) mockHardware
#define CGEventCreateMouseEvent staleMouse
#define main gamepad_main
#import "../components/gamepad/Gamepad.m"
#undef main

static void check(int index, CGEventType type, CGKeyCode key, CGEventFlags flags) {
    assert(index < count);
    CGEventRef event = events[index];
    assert(CGEventGetType(event) == type && CGEventGetFlags(event) == flags);
    if (key) assert(CGEventGetIntegerValueField(event, kCGKeyboardEventKeycode) == key);
}

int main(int argc, char **argv) {
    @autoreleasepool {
        assert(argc == 2);
        Mapper *mapper = [Mapper new];
        mapper.mapping = readMapping(@(argv[1]));
        GamepadApp *app = [GamepadApp new];
        mapper.emit = ^(NSString *action, BOOL down) { [app emit:action down:down]; };
        CGEventFlags cmd = kCGEventFlagMaskCommand;
        for (int scenario = 0; scenario < 4; scenario++) {
            BOOL physical = scenario % 2;
            int modifier = scenario < 2 ? X : Y;
            CGKeyCode key = modifier == X ? kVK_ANSI_W : kVK_ANSI_Q;
            mockHardware = physical ? cmd : 0;
            [mapper tick:(Frame){0} time:0];
            Frame chord = {.buttons=(1u << modifier) | (1u << View)};
            [mapper tick:chord time:1];
            if (modifier == Y) [mapper tick:chord time:2];
            // Release the chord and pull R2 on the very same frame.
            [mapper tick:(Frame){.triggers={0,1}} time:2.01];
            [mapper tick:(Frame){0} time:2.1];
            int i = 0;
            if (!physical) check(i++, kCGEventFlagsChanged, kVK_Command, cmd);
            check(i++, kCGEventKeyDown, key, cmd);
            check(i++, kCGEventKeyUp, key, cmd);
            if (!physical) check(i++, kCGEventFlagsChanged, kVK_Command, 0);
            check(i++, kCGEventLeftMouseDown, 0, mockHardware);
            check(i++, kCGEventLeftMouseUp, 0, mockHardware);
            assert(count == i);
            while (count) CFRelease(events[--count]);
        }
    }
}
