// One worker owns one target. All entry points and AX callbacks run on its main thread.
#import <AppKit/AppKit.h>
#import <ApplicationServices/ApplicationServices.h>

static NSRunningApplication *target;
static AXUIElementRef app;
static AXObserverRef observer;
static NSArray *attributes;
static NSArray *windows;
static NSMapTable *previous;
static NSUInteger nextID, events;
static NSData *reply;
static BOOL subscribed;

static void changed(AXObserverRef sender, AXUIElementRef element, CFStringRef name, void *context) {
    (void)sender; (void)element; (void)name; (void)context;
    events++;
}

bool magister_trusted(void) { return AXIsProcessTrusted(); }

bool magister_open(pid_t pid) {
    @autoreleasepool {
        if (target || pid <= 0) return false;
        target = [NSRunningApplication runningApplicationWithProcessIdentifier:pid];
        if (!target || target.terminated) return false;
        if (!AXIsProcessTrusted()) return true;
        app = AXUIElementCreateApplication(pid);
        AXUIElementSetMessagingTimeout(app, 0.4);
        attributes = @[@"AXRole", @"AXSubrole", @"AXTitle", @"AXEnabled", @"AXChildren",
                       @"AXPosition", @"AXSize", @"AXExpanded", @"AXDescription"];
        if (AXObserverCreate(pid, changed, &observer) == kAXErrorSuccess) {
            CFRunLoopAddSource(CFRunLoopGetCurrent(), AXObserverGetRunLoopSource(observer),
                               kCFRunLoopDefaultMode);
            for (NSString *name in @[@"AXWindowCreated", @"AXFocusedWindowChanged", @"AXMenuOpened"])
                AXObserverAddNotification(observer, app, (__bridge CFStringRef)name, NULL);
        }
        return true;
    }
}

bool magister_alive(void) { @autoreleasepool { return target && !target.terminated; } }

uint64_t magister_events(void) {
    @autoreleasepool {
        // Drain already queued notifications without adding a sleep to every query.
        for (int i = 0; i < 32 && CFRunLoopRunInMode(kCFRunLoopDefaultMode, 0, true)
             == kCFRunLoopRunHandledSource; ++i) {}
        return events;
    }
}

static void watch(NSArray *current) {
    if (!observer || [windows isEqual:current]) return;
    NSArray *names = @[@"AXLayoutChanged", @"AXCreated", @"AXValueChanged", @"AXMoved",
                       @"AXResized", @"AXTitleChanged", @"AXUIElementDestroyed"];
    for (id old in windows)
        if (![current containsObject:old])
            for (NSString *name in names)
                AXObserverRemoveNotification(observer, (__bridge AXUIElementRef)old,
                                             (__bridge CFStringRef)name);
    subscribed = current.count > 0;
    for (id win in current) {
        BOOL listening = NO;
        for (NSString *name in names) {
            AXError status = AXObserverAddNotification(observer, (__bridge AXUIElementRef)win,
                                                        (__bridge CFStringRef)name, NULL);
            listening |= status == kAXErrorSuccess || status == kAXErrorNotificationAlreadyRegistered;
        }
        subscribed &= listening;
    }
    windows = [current copy];
}

static BOOL value(id obj, AXValueType kind, void *dest) {
    return CFGetTypeID((__bridge CFTypeRef)obj) == AXValueGetTypeID()
        && AXValueGetValue((__bridge AXValueRef)obj, kind, dest);
}

static double backingScale(CGRect rect, NSMutableSet *issues) {
    NSArray *screens = NSScreen.screens;
    double primaryHeight = NSScreen.screens.firstObject.frame.size.height;
    double best = 0, scale = 1;
    for (NSScreen *screen in screens) {
        CGRect frame = screen.frame;
        frame.origin.y = primaryHeight - CGRectGetMaxY(frame);
        CGRect intersection = CGRectIntersection(rect, frame);
        double area = intersection.size.width * intersection.size.height;
        if (area > best) { best = area; scale = screen.backingScaleFactor; }
    }
    if (!best) [issues addObject:@"unverified_scale"];
    return scale;
}

static NSDictionary *walk(id element, int depth, CGPoint origin, double scale,
                           NSMapTable *ids, NSMutableSet *issues, NSMutableArray *frames) {
    if (depth > 64 || ids.count >= 50000) {
        [issues addObject:@"tree_limit"];
        return nil;
    }
    if ([ids objectForKey:element]) {
        [issues addObject:@"ax_duplicate_reference"];
        return nil;
    }
    AXUIElementRef ref = (__bridge AXUIElementRef)element;
    CFArrayRef raw = NULL;
    pid_t pid = 0;
    if (AXUIElementGetPid(ref, &pid) || pid != target.processIdentifier ||
        AXUIElementCopyMultipleAttributeValues(ref, (__bridge CFArrayRef)attributes, 0, &raw)) {
        [issues addObject:@"ax_partial"];
        return nil;
    }
    NSArray *v = CFBridgingRelease(raw);
    if (v.count != attributes.count) { [issues addObject:@"ax_partial"]; return nil; }
    NSNumber *identity = [previous objectForKey:element] ?: @(++nextID);
    [ids setObject:identity forKey:element];
    static NSDictionary *roles;
    if (!roles) roles = @{@"AXWindow":@"window", @"AXButton":@"button", @"AXMenuItem":@"menuItem",
                          @"AXTextField":@"field", @"AXStaticText":@"text", @"AXMenu":@"menu",
                          @"AXGroup":@"group", @"AXCheckBox":@"checkBox", @"AXToolbar":@"toolbar"};
    BOOL field = [v[0] isEqual:@"AXTextField"];
    BOOL secret = [v[1] isEqual:@"AXSecureTextField"] || (field && ![v[1] isKindOfClass:NSString.class]);
    NSMutableArray *children = [NSMutableArray array];
    NSMutableDictionary *node = [@{@"identity":identity, @"role":roles[v[0]] ?: @"unknown",
        @"sources":@[@"ax"], @"sensitive":@(secret), @"children":children} mutableCopy];
    if (!secret) {
        for (id title in @[v[2], v[8]]) {
            if ([title isKindOfClass:NSString.class] && [title length]) { node[@"name"] = title; break; }
        }
    }
    if ([v[3] isKindOfClass:NSNumber.class]) node[@"enabled"] = @([v[3] boolValue]);
    if ([v[7] isKindOfClass:NSNumber.class]) node[@"expanded"] = @([v[7] boolValue]);
    CGPoint p;
    CGSize size;
    if (value(v[5], kAXValueCGPointType, &p) && value(v[6], kAXValueCGSizeType, &size)) {
        if (!depth) {
            origin = p;
            scale = backingScale((CGRect){p, size}, issues);
            [frames addObject:@{@"origin":@[@(p.x), @(p.y)], @"scale":@(scale)}];
        }
        node[@"box"] = @[@((p.x-origin.x)*scale), @((p.y-origin.y)*scale),
                         @(size.width*scale), @(size.height*scale)];
    }
    if (!secret && [v[4] isKindOfClass:NSArray.class]) {
        if ([v[4] count] > 10000) { [issues addObject:@"tree_limit"]; return nil; }
        for (id child in v[4]) {
            NSDictionary *n = walk(child, depth+1, origin, scale, ids, issues, frames);
            if (n) [children addObject:n];
        }
    }
    return node;
}

static const void *serialize(NSDictionary *data, size_t *length) {
    reply = [NSJSONSerialization dataWithJSONObject:data options:0 error:nil];
    *length = reply.length;
    return reply.bytes;
}

// The returned bytes remain valid until the next snapshot, within this worker only.
const void *magister_read(size_t *length) {
    @autoreleasepool {
        if (!magister_alive()) return serialize(@{@"error":@"TARGET_GONE"}, length);
        if (!app || !AXIsProcessTrusted())
            return serialize(@{@"issues":@[@"ax_permission_missing"],@"roots":@[]}, length);
        CFTypeRef copied = NULL;
        AXError status = AXUIElementCopyAttributeValue(app, kAXWindowsAttribute, &copied);
        NSArray *wins = CFBridgingRelease(copied);
        if (status || ![wins isKindOfClass:NSArray.class] || !wins.count)
            return serialize(@{@"issues":@[@"ax_windows_unavailable"],@"roots":@[]}, length);
        watch(wins);
        NSMapTable *ids = [NSMapTable strongToStrongObjectsMapTable];
        NSMutableArray *roots = [NSMutableArray array], *frames = [NSMutableArray array];
        NSMutableSet *issues = [NSMutableSet set];
        if (!subscribed) [issues addObject:@"polling"];
        for (id win in wins) {
            NSDictionary *root = walk(win, 0, CGPointZero, 1, ids, issues, frames);
            if (root) [roots addObject:root];
        }
        if ([issues containsObject:@"tree_limit"]) return serialize(@{@"error":@"TREE_LIMIT"}, length);
        previous = ids;
        return serialize(@{@"roots":roots, @"issues":issues.allObjects, @"windows":frames}, length);
    }
}

#import <ScreenCaptureKit/ScreenCaptureKit.h>

typedef struct {
    uint32_t width, height;
    double scale, x, y;
} Surface;

static BOOL awaitCapture(dispatch_semaphore_t done) {
    NSDate *limit = [NSDate dateWithTimeIntervalSinceNow:3];
    while (dispatch_semaphore_wait(done, DISPATCH_TIME_NOW)) {
        if (limit.timeIntervalSinceNow <= 0) return NO;
        CFRunLoopRunInMode(kCFRunLoopDefaultMode, 0.002, false);
    }
    return YES;
}

// Only a verified fixture window may be requested. Never substitute a display crop.
const void *magister_capture(CGWindowID handle, Surface *out) {
    @autoreleasepool {
        if (!handle || !magister_alive() || !CGPreflightScreenCaptureAccess()) return NULL;
        if (@available(macOS 14.0, *)) {
            // ScreenCaptureKit needs an initialized window server connection.
            [NSApplication.sharedApplication setActivationPolicy:NSApplicationActivationPolicyProhibited];
            dispatch_semaphore_t listed = dispatch_semaphore_create(0);
            __block SCWindow *window = nil;
            pid_t pid = target.processIdentifier;
            [SCShareableContent getShareableContentExcludingDesktopWindows:YES onScreenWindowsOnly:YES
                completionHandler:^(SCShareableContent *content, NSError *error) {
                    if (!error) {
                        for (SCWindow *candidate in content.windows) {
                            if (candidate.windowID == handle && candidate.owningApplication.processID == pid) {
                                window = candidate;
                                break;
                            }
                        }
                    }
                    dispatch_semaphore_signal(listed);
                }];
            if (!awaitCapture(listed) || !window || !magister_alive()) return NULL;
            SCContentFilter *filter = [[SCContentFilter alloc] initWithDesktopIndependentWindow:window];
            SCStreamConfiguration *config = [SCStreamConfiguration new];
            double scale = filter.pointPixelScale;
            CGRect rect = window.frame;
            long w = lround(rect.size.width * scale), h = lround(rect.size.height * scale);
            if (w < 1 || h < 1 || w > 32768 || h > 32768 || w*h > 20000000) return NULL;
            config.width = w;
            config.height = h;
            config.showsCursor = NO;
            config.ignoreShadowsSingleWindow = YES;
            dispatch_semaphore_t captured = dispatch_semaphore_create(0);
            __block id frame = nil;
            [SCScreenshotManager captureImageWithFilter:filter configuration:config
                completionHandler:^(CGImageRef image, NSError *error) {
                    if (!error && image) frame = (__bridge id)image;
                    dispatch_semaphore_signal(captured);
                }];
            if (!awaitCapture(captured) || !frame || !magister_alive()) return NULL;
            CGImageRef image = (__bridge CGImageRef)frame;
            if (CGImageGetWidth(image) != (size_t)w || CGImageGetHeight(image) != (size_t)h) return NULL;
            NSMutableData *pixels = [NSMutableData dataWithLength:w*h*4];
            CGColorSpaceRef rgb = CGColorSpaceCreateWithName(kCGColorSpaceSRGB);
            CGContextRef ctx = CGBitmapContextCreate(pixels.mutableBytes, w, h, 8, 4*w, rgb,
                                                     kCGImageAlphaNoneSkipLast | kCGBitmapByteOrder32Big);
            CGColorSpaceRelease(rgb);
            if (!ctx) return NULL;
            CGContextDrawImage(ctx, CGRectMake(0, 0, w, h), image);
            CGContextRelease(ctx);
            *out = (Surface){(uint32_t)w, (uint32_t)h, scale, rect.origin.x, rect.origin.y};
            reply = pixels;
            return reply.bytes;
        }
        return NULL;
    }
}
