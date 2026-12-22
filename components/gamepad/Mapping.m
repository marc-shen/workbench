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
        @"cmd+tab": @(kVK_Tab), @"cmd+space": @(kVK_Space), @"cmd+w": @(kVK_ANSI_W), @"cmd+q": @(kVK_ANSI_Q), @"cmd+t": @(kVK_ANSI_T),
        @"cmd+c": @(kVK_ANSI_C), @"cmd+v": @(kVK_ANSI_V),
        @"cmd+f": @(kVK_ANSI_F), @"cmd+r": @(kVK_ANSI_R), @"cmd+shift+3": @(kVK_ANSI_3)
    };
    return table;
}

static NSDictionary *readMapping(NSString *path) {
    NSData *data = [NSData dataWithContentsOfFile:path];
    NSDictionary *map = data ? [NSJSONSerialization JSONObjectWithData:data options:0 error:nil] : nil;
    if (![map isKindOfClass:NSDictionary.class]) return nil;
    NSNumber *speed = map[@"PointerSpeed"], *power = map[@"PointerPower"];
    if (map.count != ButtonCount + (map[@"LeftStick"] != nil) + (speed != nil) + (power != nil)) return nil;
    if (power && (![power isKindOfClass:NSNumber.class] ||
                  CFGetTypeID((__bridge CFTypeRef)power) == CFBooleanGetTypeID() ||
                  !(power.doubleValue >= 1 && power.doubleValue <= 3))) return nil;
    if (speed && (![speed isKindOfClass:NSNumber.class] ||
                  CFGetTypeID((__bridge CFTypeRef)speed) == CFBooleanGetTypeID() ||
                  !(speed.doubleValue >= 0.5 && speed.doubleValue <= 3))) return nil;
    if (map[@"LeftStick"] && ![@[@"pages", @"mouse", @"scroll"] containsObject:map[@"LeftStick"]]) return nil;
    NSArray *special = @[@"click", @"rightclick", @"scroll-up", @"scroll-down",
                         @"volume-up", @"volume-down", @"none"];
    for (int i = 0; i < ButtonCount; i++) {
        NSString *action = map[names[i]];
        if ((i == X && [action isEqual:@"media"]) || (i == Y && [action isEqual:@"display"])) continue;
        if (![action isKindOfClass:NSString.class] ||
            (!keys()[action] && ![special containsObject:action])) return nil;
    }
    return map;
}

typedef struct {
    unsigned buttons;
    BOOL home;
    float lx, ly, rx, ry, triggers[2];
} Frame;

// Apply the dead zone and response curve to the radius, keeping the input angle.
static const double deadZone = 0.15;
static CGPoint stick(double x, double y, double maximum, double power, CGPoint *remainder) {
    double radius = hypot(x, y);
    if (radius <= deadZone) {
        *remainder = CGPointZero;
        return CGPointZero;
    }
    double v = (fmin(radius, 1) - deadZone) / (1 - deadZone);
    // Scroll retains its existing curve. Pointer power 1 is linear.
    double response = power == 0 ? v * (0.15 + 0.85 * v) : pow(v, power);
    double scale = maximum * response / radius;
    // Carry subpixel motion forward even when the OS rounds cursor positions.
    double dx = remainder->x + x * scale, dy = remainder->y + y * scale;
    CGPoint delta = CGPointMake(round(dx), round(dy));
    *remainder = CGPointMake(dx - delta.x, dy - delta.y);
    return delta;
}

// Keep the hit point on the display but retain motion into the edge for macOS.
static CGEventRef pointerEvent(CGPoint target, CGPoint delta, CGRect bounds, BOOL dragging) {
    if (!CGRectIsEmpty(bounds)) {
        target.x = fmax(CGRectGetMinX(bounds), fmin(target.x, CGRectGetMaxX(bounds) - 1));
        target.y = fmax(CGRectGetMinY(bounds), fmin(target.y, CGRectGetMaxY(bounds) - 1));
    }
    CGEventRef event = CGEventCreateMouseEvent(NULL, dragging ? kCGEventLeftMouseDragged : kCGEventMouseMoved,
                                              target, kCGMouseButtonLeft);
    if (event) {
        CGEventSetIntegerValueField(event, kCGMouseEventDeltaX, (int64_t)delta.x);
        CGEventSetIntegerValueField(event, kCGMouseEventDeltaY, (int64_t)delta.y);
    }
    return event;
}

// Click count is per press, independent of how many controls hold the button.
typedef struct {
    CGPoint origin;
    double pressedAt;
    int count;
    BOOL interrupted;
} ClickSequence;

static void trackClickMotion(ClickSequence *sequence, CGPoint point) {
    if (hypot(point.x - sequence->origin.x, point.y - sequence->origin.y) > 4)
        sequence->interrupted = YES;
}

static CGEventRef leftButtonEvent(ClickSequence *sequence, BOOL down, CGPoint point,
                                  double now, double interval) {
    trackClickMotion(sequence, point);
    if (down) {
        BOOL repeat = !sequence->interrupted && now - sequence->pressedAt <= interval;
        sequence->count = repeat ? sequence->count + 1 : 1;
        sequence->pressedAt = now;
        sequence->origin = point;
        sequence->interrupted = NO;
    }
    CGEventRef event = CGEventCreateMouseEvent(NULL, down ? kCGEventLeftMouseDown : kCGEventLeftMouseUp,
                                               point, kCGMouseButtonLeft);
    if (event) CGEventSetIntegerValueField(event, kCGMouseEventClickState, sequence->count);
    return event;
}

// Keyboard coordinates use the top-left origin returned by Accessibility.
static NSUInteger nextKeyIndex(NSArray<NSValue *> *keys, NSUInteger index, NSString *action) {
    CGRect from = keys[index].rectValue;
    BOOL horizontal = [action isEqual:@"key-left"] || [action isEqual:@"key-right"];
    int sign = ([action isEqual:@"key-left"] || [action isEqual:@"key-up"]) ? -1 : 1;
    NSUInteger result = index;
    double best = INFINITY;
    for (NSUInteger i = 0; i < keys.count; i++) {
        CGRect to = keys[i].rectValue;
        double dx = CGRectGetMidX(to) - CGRectGetMidX(from);
        double dy = CGRectGetMidY(to) - CGRectGetMidY(from);
        double forward = sign * (horizontal ? dx : dy);
        double span = horizontal ? from.size.width + to.size.width : from.size.height + to.size.height;
        if (forward < span / 2 - 1) continue;
        // Measure to the edge of wide keys, so Space and Return stay reachable.
        double side = fabs(horizontal ? dy : dx);
        double gap = fmax(0, side - (horizontal ? to.size.height : to.size.width) / 2);
        double score = forward - span / 2 + 2 * gap + 0.2 * side;
        if (score < best) { best = score; result = i; }
    }
    return result;
}

@interface Mapper : NSObject
@property(nonatomic) BOOL keyboardVisible;
@property BOOL paused;
@property BOOL slowPointer;
@property BOOL ready;
@property unsigned previous;
@property NSDictionary *mapping;
@property (copy) BOOL (^launchpadVisible)(void);
@property (copy) void (^emit)(NSString *action, BOOL down);
@property (copy) void (^scroll)(CGPoint delta);
@property (copy) void (^move)(CGPoint delta);
@end

@implementation Mapper {
    double _next[ButtonCount], _nextPage;
    int _page, _stickDirection;
    BOOL _switching, _speedChord, _keyboardChord;
    double _switchAt, _homeAt;
    BOOL _homeDown;
    CGPoint _pointerRest, _scrollRest;
    NSString *_held[ButtonCount];
}

- (void)reset {
    if (_switching) {
        _emit(@"switch-cancel", YES);
        _emit(@"switch-hold", NO);
        _switching = NO;
    }
    for (int i = 0; i < ButtonCount; i++) {
        if ([_held[i] isEqual:@"click"] || [_held[i] isEqual:@"key-shift"]) _emit(_held[i], NO);
        _held[i] = nil;
        _next[i] = 0;
    }
    _homeDown = NO;
    _speedChord = _keyboardChord = NO;
    _previous = 0;
    _ready = NO;
    _page = _stickDirection = 0;
    _pointerRest = _scrollRest = CGPointZero;
}

- (void)setKeyboardVisible:(BOOL)visible {
    if (_keyboardVisible == visible) return;
    // Require a neutral frame before interpreting held controls in the new mode.
    [self reset];
    _keyboardVisible = visible;
}

- (unsigned)keyboardButtons:(unsigned)buttons frame:(Frame)frame {
    unsigned arrows = (1u << Up) | (1u << Down) | (1u << Left) | (1u << Right);
    if ((buttons & (arrows | (1u << LSB))) || hypot(frame.lx, frame.ly) < 0.32) {
        _stickDirection = 0;
    } else if (hypot(frame.lx, frame.ly) >= 0.55) {
        // Keep the current axis near diagonals to avoid zigzagging between keys.
        double bias = (_stickDirection == Up || _stickDirection == Down) ? 0.12 :
                      (_stickDirection == Left || _stickDirection == Right) ? -0.12 : 0;
        _stickDirection = fabs(frame.ly) + bias >= fabs(frame.lx)
            ? (frame.ly > 0 ? Up : Down) : (frame.lx < 0 ? Left : Right);
    }
    return _stickDirection ? buttons | (1u << _stickDirection) : buttons;
}

- (void)page:(Frame)frame time:(double)now {
    double x = fabs(frame.lx), y = fabs(frame.ly);
    if (fmax(x, y) < 0.35) _page = 0;
    if (fmax(x, y) < 0.6) return;
    int direction = y >= x ? (frame.ly > 0 ? Up : Down) : (frame.lx < 0 ? Left : Right);
    if (_page && (_page != direction || now < _nextPage)) return;
    NSString *action = (@[@"pageup", @"pagedown", @"page-left", @"page-right"])[direction - Up];
    _emit(action, YES);
    _emit(action, NO);
    _nextPage = now + (_page ? 0.32 : 0.5);
    _page = direction;
}

- (void)tick:(Frame)frame time:(double)now {
    unsigned buttons = frame.buttons;
    for (int i = LT; i <= RT; i++) {
        unsigned bit = 1u << i;
        if (frame.triggers[i-LT] >= ((_previous & bit) ? 0.18 : 0.25)) buttons |= bit;
    }
    if (!_ready) {
        _ready = !frame.home && !buttons && hypot(frame.lx, frame.ly) <= deadZone && hypot(frame.rx, frame.ry) <= deadZone;
        return;
    }
    unsigned pair = (1u << View) | (1u << Menu);
    if ((buttons & pair) == pair) {
        [self reset];
        _paused = !_paused;
        return;
    }
    if (_paused) return;
    // Start Home only from neutral. Never steal an existing drag or Select hold.
    if (frame.home && !_homeDown && !_keyboardVisible && !_previous && !buttons) {
        _homeDown = YES;
        _homeAt = now;
    }
    if (_homeDown) {
        if (!frame.home) {
            if (_switching) _emit(@"switch-hold", NO);
            else if (now - _homeAt < 0.5) _emit(@"launchpad", YES);
            _switching = NO;
            _homeDown = NO;
            _previous = 0;
            _ready = !buttons;
            return;
        }
        if (!_switching && now - _homeAt >= 0.5) {
            _switching = YES;
            _emit(@"switch-hold", YES);
        }
        if (_switching) {
            unsigned pressed = buttons & ~_previous;
            if (pressed & (1u << Left)) _emit(@"switch-left", YES);
            if (pressed & (1u << Right)) _emit(@"switch-right", YES);
        }
        _previous = buttons;
        return;
    }
    if (_keyboardVisible) {
        buttons = [self keyboardButtons:buttons frame:frame];
        frame.lx = frame.ly = 0;
        // Shift must reach the keyboard before A, even on the same frame.
        unsigned shift = 1u << LT;
        if ((buttons ^ _previous) & shift) {
            _held[LT] = (buttons & shift) ? @"key-shift" : nil;
            _emit(@"key-shift", (buttons & shift) != 0);
        }
    }
    // Leave a short window for View + Menu. A tap still switches on release.
    unsigned view = 1u << View, horizontal = (1u << Left) | (1u << Right);
    BOOL media = !_keyboardVisible && (buttons & (1u << X)) && [_mapping[@"X"] isEqual:@"media"];
    BOOL display = !_keyboardVisible && (buttons & (1u << Y)) && [_mapping[@"Y"] isEqual:@"display"];
    // Reserve Select until release even if the quit chord is cancelled or has fired.
    if ((buttons & view) && !(_previous & view)) {
        if (media) _held[View] = @"cmd+w";
        else if (display) {
            _held[View] = @"none";
            _next[View] = now + 1.0;
        }
    }
    if (_next[View] > 0) {
        if (!display || !(buttons & view) || media) {
            _next[View] = 0;
        } else if (now >= _next[View]) {
            _next[View] = 0;
            _emit(@"cmd+q", YES);
            _emit(@"cmd+q", NO);
        }
    }
    BOOL select = !_held[View] && !_keyboardVisible && [_mapping[@"View"] isEqual:@"cmd+tab"] && (buttons & view);
    if (select) {
        if (!(_previous & view)) _switchAt = now + 0.12;
        if (!_switching && (now >= _switchAt || (buttons & horizontal))) {
            _switching = YES;
            _emit(@"switch-hold", YES);
        }
    }
    // Latch the chord until Start is released, even if X lifts first.
    if (media && (buttons & (1u << Menu)) && !_keyboardChord) {
        _keyboardChord = YES;
        _emit(@"keyboard-viewer", YES);
    }
    // Consume L3 until release, including when X is released first.
    unsigned l3 = 1u << LSB;
    if (!(buttons & l3)) _speedChord = NO;
    if (!select && media && (buttons & l3) && !(_previous & l3)) {
        _speedChord = YES;
        _slowPointer = !_slowPointer;
        _pointerRest = _scrollRest = CGPointZero;
    }
    if (_speedChord) frame.lx = frame.ly = 0;
    for (int i = 0; i < ButtonCount; i++) {
        unsigned bit = 1u << i;
        if (_keyboardVisible && i == LT) continue;
        if (pair & bit) {
            if ((_previous & bit) && !(buttons & bit)) {
                if (_keyboardVisible) {
                    NSString *action = i == Menu ? @"enter" : @"key-input-source";
                    _emit(action, YES);
                    _emit(action, NO);
                } else if (i == Menu && _keyboardChord) {
                    _keyboardChord = NO;
                } else if (i == View && _switching) {
                    _emit(@"switch-hold", NO);
                    _switching = NO;
                } else {
                    NSString *action = _held[i] ?: _mapping[names[i]];
                    _held[i] = nil;
                    if ([action isEqual:@"none"]) continue;
                    _emit(action, YES);
                    _emit(action, NO);
                }
            }
            continue;
        }
        if (!(buttons & bit)) {
            if (_held[i]) _emit(_held[i], NO);
            _held[i] = nil;
            continue;
        }
        NSString *action = _mapping[names[i]];
        if ((i == X && media) || (i == Y && display) || (i == LSB && _speedChord)) continue;
        if (select) {
            action = i == Left ? @"switch-left" : i == Right ? @"switch-right" : @"none";
        } else if (_keyboardVisible) {
            static NSString *const typing[ButtonCount] = {
                [A] = @"key-press", [B] = @"key-close", [X] = @"backspace", [Y] = @"space",
                [Up] = @"key-up", [Down] = @"key-down", [Left] = @"key-left", [Right] = @"key-right",
                [LB] = @"key-chinese", [RB] = @"key-english",
                [LSB] = @"key-caps", [RT] = @"click", [RSB] = @"click"
            };
            action = typing[i] ?: @"none";
        } else if (media && (i == LB || i == RB)) {
            action = i == LB ? @"cmd+c" : @"cmd+v";
        } else if (i >= Up && i <= Right) {
            if (media && display) action = (@[@"cmd+shift+[", @"cmd+shift+]", @"cmd+[", @"cmd+]"])[i-Up];
            else if (media) action = (@[@"volume-up", @"volume-down", @"previous", @"next"])[i-Up];
            else if (display) action = (@[@"brightness-up", @"brightness-down", @"pause", @"play"])[i-Up];
            // Dock already handles the physical D-pad. Suppress only the matching
            // synthetic arrow, latching the decision until the button is released.
            else if (!(_previous & bit) && [action isEqual:names[i].lowercaseString] &&
                     _launchpadVisible && _launchpadVisible()) continue;
        }
        // Latch until release. Lifting a modifier first must not leak an arrow.
        if (!(_previous & bit)) {
            _held[i] = action;
            if (![action isEqual:@"none"]) _emit(action, YES);
            _next[i] = now + ([action hasPrefix:@"scroll-"] ? 0.2 : 0.4);
        } else if ([_held[i] isEqual:action] && now >= _next[i] &&
                   ((_keyboardVisible && i == X) ||
                    (i >= Up && i <= Right && [action hasPrefix:@"key-"]) ||
                    [action hasPrefix:@"scroll-"] || [action hasPrefix:@"volume-"] ||
                    [action hasPrefix:@"brightness-"])) {
            _emit(action, YES);
            _next[i] = now + (i >= LT ? 0.25 - frame.triggers[i-LT] * 0.20 : 0.10);
        }
    }
    _previous = buttons;
    if (select) return;
    if ([_mapping[@"LeftStick"] isEqual:@"pages"]) {
        [self page:frame time:now];
    } else if ([_mapping[@"LeftStick"] isEqual:@"scroll"]) {
        // CoreGraphics scroll axes are positive toward the left and up.
        CGPoint scroll = stick(-frame.lx, frame.ly, 24, 0, &_scrollRest);
        if (scroll.x || scroll.y) _scroll(scroll);
    } else if (hypot(frame.lx, frame.ly) > hypot(frame.rx, frame.ry)) {
        // Existing dual-pointer mappings use the stronger stick.
        frame.rx = frame.lx;
        frame.ry = frame.ly;
    }
    double speed = _slowPointer ? 1 : [_mapping[@"PointerSpeed"] doubleValue];
    double power = _slowPointer ? 1 : [_mapping[@"PointerPower"] doubleValue];
    CGPoint delta = stick(frame.rx, -frame.ry, 12 * (speed ?: 1), power ?: 1, &_pointerRest);
    if (delta.x || delta.y) _move(delta);
}
@end
