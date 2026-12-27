// One worker owns one target. All entry points and AX callbacks run on its main thread.
#import <AppKit/AppKit.h>
#import <ApplicationServices/ApplicationServices.h>
#import <libproc.h>

static NSRunningApplication *target;
static AXUIElementRef app;
static AXObserverRef observer;
static NSArray *attributes;
static NSArray *windows;
static NSMapTable *previous, *cache, *building;
static NSMutableSet *dirty;
static BOOL invalidateAll;
static NSUInteger reads, reused;
static NSUInteger nextID, events;
static NSData *reply;
static BOOL subscribed;
static BOOL firstRead = YES;

static void changed(AXObserverRef sender, AXUIElementRef element, CFStringRef name,
                    CFDictionaryRef info, void *context) {
    (void)sender; (void)context;
    events++;
    if (info && CFEqual(name, kAXLayoutChangedNotification)) {
        id items = ((__bridge NSDictionary *)info)[(__bridge NSString *)kAXUIElementsKey];
        if ([items isKindOfClass:NSArray.class] && [items count]) {
            if ([items count] > 256) { invalidateAll = YES; return; }
            for (id item in items) {
                if (![previous objectForKey:item] || dirty.count >= 256) invalidateAll = YES;
                else [dirty addObject:item];
            }
            return;
        }
    }
    id key = (__bridge id)element;
    // Detached nodes and window-wide notifications have no safe local scope.
    if (!key || ![previous objectForKey:key] || dirty.count >= 256 ||
        CFEqual(name, kAXUIElementDestroyedNotification) || CFEqual(name, kAXWindowCreatedNotification))
        invalidateAll = YES;
    else [dirty addObject:key];
}

bool magister_trusted(void) { return AXIsProcessTrusted(); }

static void observeApplication(void) {
    for (NSString *name in @[@"AXWindowCreated", @"AXFocusedWindowChanged", @"AXMenuOpened",
                             @"AXTitleChanged", @"AXValueChanged"])
        AXObserverAddNotification(observer, app, (__bridge CFStringRef)name, NULL);
}

bool magister_open(pid_t pid) {
    @autoreleasepool {
        if (target || pid <= 0) return false;
        target = [NSRunningApplication runningApplicationWithProcessIdentifier:pid];
        if (!target || target.terminated) return false;
        if (!AXIsProcessTrusted()) return true;
        dirty = [NSMutableSet set];
        app = AXUIElementCreateApplication(pid);
        AXUIElementSetMessagingTimeout(app, 0.4);
        attributes = @[@"AXRole", @"AXSubrole", @"AXTitle", @"AXEnabled", @"AXChildren",
                       @"AXPosition", @"AXSize", @"AXExpanded", @"AXDescription", @"AXValue"];
        if (AXObserverCreateWithInfoCallback(pid, changed, &observer) == kAXErrorSuccess) {
            CFRunLoopAddSource(CFRunLoopGetCurrent(), AXObserverGetRunLoopSource(observer),
                               kCFRunLoopDefaultMode);
            observeApplication();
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

static NSDictionary *walk(id element, int depth,
                           NSMapTable *ids, NSMutableSet *issues, BOOL refresh) {
    if (depth > 64 || ids.count >= 50000) {
        [issues addObject:@"tree_limit"];
        return nil;
    }
    if ([ids objectForKey:element]) {
        [issues addObject:@"ax_duplicate_reference"];
        return nil;
    }
    AXUIElementRef ref = (__bridge AXUIElementRef)element;
    refresh |= [dirty containsObject:element];
    NSArray *prior = [cache objectForKey:element];
    NSArray *v = depth && !refresh ? prior : nil;
    if (v) reused++;
    else {
        reads++;
        CFArrayRef raw = NULL;
        pid_t pid = 0;
        if (AXUIElementGetPid(ref, &pid) || pid != target.processIdentifier ||
            AXUIElementCopyMultipleAttributeValues(ref, (__bridge CFArrayRef)attributes, 0, &raw)) {
            [issues addObject:@"ax_partial"];
            return nil;
        }
        v = CFBridgingRelease(raw);
        if (v.count != attributes.count) { [issues addObject:@"ax_partial"]; return nil; }
        CGPoint p1, p2;
        CGSize s1, s2;
        if (!prior || ![v[4] isEqual:prior[4]] ||
            !value(v[5], kAXValueCGPointType, &p1) || !value(prior[5], kAXValueCGPointType, &p2) ||
            !value(v[6], kAXValueCGSizeType, &s1) || !value(prior[6], kAXValueCGSizeType, &s2) ||
            !CGPointEqualToPoint(p1, p2) || !CGSizeEqualToSize(s1, s2))
            refresh = YES;
    }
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
        [building setObject:v forKey:element];
        for (id title in @[v[2], v[8]]) {
            if ([title isKindOfClass:NSString.class] && [title length]) { node[@"name"] = title; break; }
        }
    }
    // AppKit labels often have no title. Only read a static label's string,
    // never copy an editable field value into the document.
    if (!secret && !node[@"name"] && [v[0] isEqual:@"AXStaticText"] &&
        [v[9] isKindOfClass:NSString.class] && [v[9] length] && [v[9] length] <= 4096)
        node[@"name"] = v[9];
    if ([v[3] isKindOfClass:NSNumber.class]) node[@"enabled"] = @([v[3] boolValue]);
    if ([v[7] isKindOfClass:NSNumber.class]) node[@"expanded"] = @([v[7] boolValue]);
    // A JUCE toggle can be exposed as a push button with a textual
    // On/Off value. Never export arbitrary field contents as toggle state.
    if (!secret && ([v[0] isEqual:@"AXButton"] || [v[0] isEqual:@"AXCheckBox"] ||
                    [v[0] isEqual:@"AXRadioButton"])) {
        id state = v[9];
        if ([state isEqual:@"On"] || [state isEqual:@1]) node[@"checked"] = @YES;
        if ([state isEqual:@"Off"] || [state isEqual:@0]) node[@"checked"] = @NO;
    }
    CGPoint p;
    CGSize size;
    if (value(v[5], kAXValueCGPointType, &p) && value(v[6], kAXValueCGSizeType, &size)) {
        node[@"box"] = @[@(p.x), @(p.y), @(size.width), @(size.height)];
    }
    if (!secret && [v[4] isKindOfClass:NSArray.class]) {
        if ([v[4] count] > 10000) { [issues addObject:@"tree_limit"]; return nil; }
        for (id child in v[4]) {
            NSDictionary *n = walk(child, depth+1, ids, issues, refresh);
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

static BOOL justLaunched(void) {
    // NSRunningApplication.launchDate can still be nil during registration.
    // Only query the approved PID, and only on an unavailable first read.
    struct proc_bsdinfo info;
    if (proc_pidinfo(target.processIdentifier, PROC_PIDTBSDINFO, 0, &info, sizeof(info)) != sizeof(info))
        return NO;
    NSTimeInterval age = NSDate.date.timeIntervalSince1970 -
                         (info.pbi_start_tvsec + info.pbi_start_tvusec / 1e6);
    return age >= 0 && age < 5.0;
}

// The returned bytes remain valid until the next snapshot, within this worker only.
const void *magister_read(size_t *length, bool partial) {
    @autoreleasepool {
        if (!magister_alive()) return serialize(@{@"error":@"TARGET_GONE"}, length);
        if (!app || !AXIsProcessTrusted())
            return serialize(@{@"issues":@[@"ax_permission_missing"],@"roots":@[]}, length);
        // A newly registered application can expose its PID before its AX
        // server or window exists. Keep the original target and let AX events
        // wake the first read. Later queries never wait for another window.
        BOOL opening = firstRead;
        firstRead = NO;
        NSUInteger retries = 0;
        NSTimeInterval deadline = NSProcessInfo.processInfo.systemUptime + 2.0;
        NSArray *wins;
        for (;;) {
            CFTypeRef copied = NULL;
            AXError status = AXUIElementCopyAttributeValue(app, kAXWindowsAttribute, &copied);
            wins = CFBridgingRelease(copied);
            if (!status && [wins isKindOfClass:NSArray.class] && wins.count) break;
            BOOL pending = status == kAXErrorCannotComplete || status == kAXErrorNoValue ||
                           (!status && [wins isKindOfClass:NSArray.class] && !wins.count);
            NSTimeInterval remaining = deadline - NSProcessInfo.processInfo.systemUptime;
            if (!opening || !pending || retries >= 40 || remaining <= 0 || (!retries && !justLaunched()))
                return serialize(@{@"issues":@[@"ax_windows_unavailable"],@"roots":@[]}, length);
            CFRunLoopRunInMode(kCFRunLoopDefaultMode, MIN(0.05, remaining), true);
            if (!magister_alive()) return serialize(@{@"error":@"TARGET_GONE"}, length);
            if (!AXIsProcessTrusted())
                return serialize(@{@"issues":@[@"ax_permission_missing"],@"roots":@[]}, length);
            retries++;
        }
        // Initial subscriptions may also have preceded the AX server.
        if (retries && observer) observeApplication();
        BOOL refresh = !partial || invalidateAll || !dirty.count || ![windows isEqual:wins];
        watch(wins);
        reads = reused = 0;
        building = [NSMapTable strongToStrongObjectsMapTable];
        NSMapTable *ids = [NSMapTable strongToStrongObjectsMapTable];
        NSMutableArray *roots = [NSMutableArray array], *frames = [NSMutableArray array];
        NSMutableSet *issues = [NSMutableSet set];
        if (!subscribed) [issues addObject:@"polling"];
        for (NSScreen *screen in NSScreen.screens) {
            CGRect f = screen.frame;
            [frames addObject:@[@(f.origin.x), @(f.origin.y), @(f.size.width), @(f.size.height),
                                @(screen.backingScaleFactor)]];
        }
        for (id win in wins) {
            NSDictionary *root = walk(win, 0, ids, issues, refresh);
            if (root) [roots addObject:root];
        }
        if ([issues containsObject:@"tree_limit"]) return serialize(@{@"error":@"TREE_LIMIT"}, length);
        previous = ids;
        cache = issues.count ? nil : building;
        building = nil;
        [dirty removeAllObjects];
        invalidateAll = NO;
        NSMutableDictionary *traversal = [@{@"reads":@(reads), @"reused":@(reused)} mutableCopy];
        if (retries) traversal[@"windowRetries"] = @(retries);
        return serialize(@{@"roots":roots, @"issues":issues.allObjects, @"displays":frames,
                           @"traversal":traversal}, length);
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

// Resolve the requested window concurrently with AX. No pixels are
// requested until the worker has checked the native tree for sensitive nodes.
static dispatch_semaphore_t pending;
static id selected;
static CGWindowID requested;
void magister_prepare(CGWindowID handle) {
    @autoreleasepool {
        if (!handle || !magister_alive() || !CGPreflightScreenCaptureAccess()) return;
        if (@available(macOS 14.0, *)) {
            dispatch_semaphore_t listed = dispatch_semaphore_create(0);
            pending = listed;
            requested = handle;
            selected = nil;
            pid_t pid = target.processIdentifier;
            [SCShareableContent getShareableContentExcludingDesktopWindows:YES onScreenWindowsOnly:YES
                completionHandler:^(SCShareableContent *content, NSError *error) {
                    SCWindow *match = nil;
                    if (!error) for (SCWindow *candidate in content.windows) {
                        if (candidate.windowID == handle && candidate.owningApplication.processID == pid) {
                            match = candidate;
                            break;
                        }
                    }
                    dispatch_async(dispatch_get_main_queue(), ^{
                        if (listed == pending) selected = match;
                        dispatch_semaphore_signal(listed);
                    });
                }];
        }
    }
}

// Only a verified fixture window may be requested. Never substitute a display crop.
const void *magister_capture(CGWindowID handle, Surface *out) {
    @autoreleasepool {
        if (!handle || !magister_alive() || !CGPreflightScreenCaptureAccess()) return NULL;
        if (@available(macOS 14.0, *)) {
            // ScreenCaptureKit needs an initialized window server connection.
            [NSApplication.sharedApplication setActivationPolicy:NSApplicationActivationPolicyProhibited];
            if (!pending || requested != handle) magister_prepare(handle);
            BOOL ready = pending && awaitCapture(pending);
            pending = nil;
            SCWindow *window = selected;
            selected = nil;
            if (!ready || !window || !magister_alive()) return NULL;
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
#if __MAC_OS_X_VERSION_MAX_ALLOWED >= 260000
            if (@available(macOS 26.0, *)) {
                SCScreenshotConfiguration *options = [SCScreenshotConfiguration new];
                options.width = w;
                options.height = h;
                options.showsCursor = NO;
                options.ignoreShadows = YES;
                options.includeChildWindows = NO;
                options.dynamicRange = SCScreenshotDynamicRangeSDR;
                [SCScreenshotManager captureScreenshotWithFilter:filter configuration:options
                    completionHandler:^(SCScreenshotOutput *output, NSError *error) {
                        if (!error && output.sdrImage) frame = (__bridge id)output.sdrImage;
                        dispatch_semaphore_signal(captured);
                    }];
            } else
#endif
            {
                [SCScreenshotManager captureImageWithFilter:filter configuration:config
                    completionHandler:^(CGImageRef image, NSError *error) {
                        if (!error && image) frame = (__bridge id)image;
                        dispatch_semaphore_signal(captured);
                    }];
            }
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

// Native recording is opt-in, runs in the dedicated recorder process and
// never uses a display filter. The operator grants audio for the owning app.
#if __MAC_OS_X_VERSION_MAX_ALLOWED >= 150000
#import <AVFoundation/AVFoundation.h>
API_AVAILABLE(macos(15.0))
@interface MagisterRecording : NSObject <SCRecordingOutputDelegate, SCStreamDelegate>
@property(atomic) BOOL failed;
@property(atomic) BOOL started;
@property(atomic) BOOL finished;
@property(nonatomic,strong) SCStream *stream;
@property(nonatomic,strong) SCRecordingOutput *output;
@end

@implementation MagisterRecording
- (void)recordingOutputDidStartRecording:(SCRecordingOutput *)output { self.started = YES; }
- (void)recordingOutputDidFinishRecording:(SCRecordingOutput *)output { self.finished = YES; }
- (void)recordingOutput:(SCRecordingOutput *)output didFailWithError:(NSError *)error { self.failed = YES; }
- (void)stream:(SCStream *)stream didStopWithError:(NSError *)error { self.failed = YES; }
@end

static MagisterRecording *take API_AVAILABLE(macos(15.0));

static BOOL awaitRecording(BOOL starting) API_AVAILABLE(macos(15.0)) {
    NSTimeInterval until = NSProcessInfo.processInfo.systemUptime + 5;
    while (take && !take.failed && NSProcessInfo.processInfo.systemUptime < until) {
        if (starting ? take.started : take.finished) return YES;
        CFRunLoopRunInMode(kCFRunLoopDefaultMode, .01, false);
    }
    return NO;
}
#endif

bool magister_record_begin(CGWindowID handle, const char *path, int fps, int width, int height) {
#if __MAC_OS_X_VERSION_MAX_ALLOWED >= 150000
    @autoreleasepool {
        if (@available(macOS 15.0, *)) {
            if (take || !path || !handle || !magister_alive() || !CGPreflightScreenCaptureAccess()
                    || fps < 1 || fps > 30) return false;
            magister_prepare(handle);
            if (!pending || requested != handle || !awaitCapture(pending)) return false;
            pending = nil;
            SCWindow *window = selected;
            selected = nil;
            if (!window || !magister_alive() || window.windowID != handle ||
                window.owningApplication.processID != target.processIdentifier) return false;
            SCContentFilter *filter = [[SCContentFilter alloc] initWithDesktopIndependentWindow:window];
            if (lround(window.frame.size.width*filter.pointPixelScale) != width ||
                lround(window.frame.size.height*filter.pointPixelScale) != height) return false;
            SCStreamConfiguration *config = [SCStreamConfiguration new];
            config.width = width;
            config.height = height;
            config.showsCursor = NO;
            config.includeChildWindows = NO;
            config.ignoreShadowsSingleWindow = YES;
            config.minimumFrameInterval = CMTimeMake(1, fps);
            config.capturesAudio = YES;
            config.captureMicrophone = NO;
            config.sampleRate = 48000;
            config.channelCount = 2;
            SCRecordingOutputConfiguration *file = [SCRecordingOutputConfiguration new];
            file.outputURL = [NSURL fileURLWithPath:[NSString stringWithUTF8String:path]];
            file.outputFileType = AVFileTypeMPEG4;
            file.videoCodecType = AVVideoCodecTypeH264;
            take = [MagisterRecording new];
            take.output = [[SCRecordingOutput alloc] initWithConfiguration:file delegate:take];
            take.stream = [[SCStream alloc] initWithFilter:filter configuration:config delegate:take];
            NSError *error = nil;
            if (![take.stream addRecordingOutput:take.output error:&error]) return false;
            [take.stream startCaptureWithCompletionHandler:^(NSError *err) {
                if (err) take.failed = YES;
            }];
            return awaitRecording(YES);
        }
    }
#endif
    return false;
}

double magister_record_end(void) {
#if __MAC_OS_X_VERSION_MAX_ALLOWED >= 150000
    @autoreleasepool {
        if (@available(macOS 15.0, *)) {
            if (!take) return 0;
            [take.stream stopCaptureWithCompletionHandler:^(NSError *err) {
                if (err) take.failed = YES;
            }];
            BOOL ok = awaitRecording(NO);
            double duration = ok ? CMTimeGetSeconds(take.output.recordedDuration) : 0;
            take = nil;
            return duration;
        }
    }
#endif
    return 0;
}
