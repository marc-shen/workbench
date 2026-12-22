// Input state and configuration. Tests feed synthetic frames without posting OS events.
#import <Foundation/Foundation.h>
#import <CoreGraphics/CoreGraphics.h>
#import <Carbon/Carbon.h>

enum {
    A, B, X, Y, LB, RB, Up, Down, Left, Right, LSB, RSB, View, Menu, Share,
    LT, RT, ButtonCount
};
static NSString *const names[] = {
    @"A", @"B", @"X", @"Y", @"LB", @"RB", @"Up", @"Down", @"Left", @"Right",
    @"LSB", @"RSB", @"View", @"Menu", @"Share", @"LT", @"RT"
};

static NSDictionary *keys(void) {
    static NSDictionary *table;
    if (!table) table = @{
        @"left": @(kVK_LeftArrow), @"right": @(kVK_RightArrow),
        @"up": @(kVK_UpArrow), @"down": @(kVK_DownArrow),
        @"space": @(kVK_Space), @"escape": @(kVK_Escape), @"enter": @(kVK_Return),
        @"tab": @(kVK_Tab), @"pageup": @(kVK_PageUp), @"pagedown": @(kVK_PageDown),
        @"backspace": @(kVK_Delete), @"delete": @(kVK_ForwardDelete),
        @"cmd+[": @(kVK_ANSI_LeftBracket), @"cmd+]": @(kVK_ANSI_RightBracket),
        @"cmd+shift+[": @(kVK_ANSI_LeftBracket), @"cmd+shift+]": @(kVK_ANSI_RightBracket),
        @"cmd+space": @(kVK_Space), @"cmd+w": @(kVK_ANSI_W), @"cmd+t": @(kVK_ANSI_T),
        @"cmd+f": @(kVK_ANSI_F), @"cmd+r": @(kVK_ANSI_R), @"cmd+shift+3": @(kVK_ANSI_3)
    };
    return table;
}

static NSDictionary *readMapping(NSString *path) {
    NSData *data = [NSData dataWithContentsOfFile:path];
    NSDictionary *map = data ? [NSJSONSerialization JSONObjectWithData:data options:0 error:nil] : nil;
    if (![map isKindOfClass:NSDictionary.class] || map.count != ButtonCount) return nil;
    NSArray *special = @[@"click", @"rightclick", @"scroll-up", @"scroll-down",
                         @"volume-up", @"volume-down", @"none"];
    for (int i = 0; i < ButtonCount; i++) {
        NSString *action = map[names[i]];
        if (![action isKindOfClass:NSString.class] ||
            (!keys()[action] && ![special containsObject:action])) return nil;
    }
    return map;
}

typedef struct {
    unsigned buttons;
    float lx, ly, rx, ry, triggers[2];
} Frame;

static double speed(double value) {
    double v = fmax(0, (fabs(value) - 0.18) / 0.82);
    return copysign(12 * v * v, value);
}

static CGPoint movement(Frame f) {
    // Choose one whole stick so noise on the other axis cannot cancel movement.
    BOOL right = hypot(f.rx, f.ry) > hypot(f.lx, f.ly);
    return CGPointMake(speed(right ? f.rx : f.lx), -speed(right ? f.ry : f.ly));
}

@interface Mapper : NSObject
@property BOOL paused;
@property BOOL ready;
@property unsigned previous;
@property NSDictionary *mapping;
@property (copy) void (^emit)(NSString *action, BOOL down);
@property (copy) void (^move)(CGPoint delta);
@end

@implementation Mapper {
    double _next[2];
}

- (void)reset {
    for (int i = 0; i < LT; i++) {
        if (i != View && i != Menu && (_previous & (1u << i)) && [_mapping[names[i]] isEqual:@"click"])
            _emit(@"click", NO);
    }
    _previous = 0;
    _ready = NO;
    _next[0] = _next[1] = 0;
}

- (void)tick:(Frame)frame time:(double)now {
    unsigned buttons = frame.buttons;
    CGPoint delta = movement(frame);
    if (!_ready) {
        // On reconnect, permission changes or resume, wait for neutral controls.
        _ready = !buttons && !delta.x && !delta.y &&
                 frame.triggers[0] < 0.25 && frame.triggers[1] < 0.25;
        return;
    }
    unsigned pair = (1u << View) | (1u << Menu);
    if ((buttons & pair) == pair) {
        [self reset];
        _paused = !_paused;
        return;
    }
    if (_paused) return;
    unsigned changed = buttons ^ _previous;
    _previous = buttons;
    for (int i = 0; i < LT; i++) {
        unsigned bit = 1u << i;
        if (!(changed & bit)) continue;
        NSString *action = _mapping[names[i]];
        if (pair & bit) {
            // Delay single View/Menu actions until release to distinguish a chord.
            if (!(buttons & bit)) {
                _emit(action, YES);
                _emit(action, NO);
            }
        } else {
            _emit(action, (buttons & bit) != 0);
        }
    }
    if (delta.x || delta.y) _move(delta);
    for (int i = 0; i < 2; i++) {
        float value = frame.triggers[i];
        if (value < 0.25) {
            _next[i] = 0;
        } else if (now >= _next[i]) {
            NSString *action = _mapping[names[LT+i]];
            _emit(action, YES);
            _emit(action, NO);
            _next[i] = now + 0.20 - (value - 0.25) * 0.20;
        }
    }
}
@end
