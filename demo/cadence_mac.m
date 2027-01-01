// Diagnostic signal source. The recorder has no access to this frame counter
// except through the contents of its approved window.
#import <AppKit/AppKit.h>
#import <AVFoundation/AVFoundation.h>
#import <QuartzCore/QuartzCore.h>

@interface Cadence : NSObject {
    NSWindow *window;
    CALayer *bits[16], *bar;
    CATextLayer *label;
    AVAudioEngine *engine;
    CADisplayLink *link;
    uint32_t ticks;
}
- (void)start:(BOOL)audio front:(BOOL)front;
@end

@implementation Cadence
- (void)startTone {
    // One seamless second of a quiet, non-musical calibration signal.
    AVAudioFormat *format = [[AVAudioFormat alloc] initStandardFormatWithSampleRate:48000 channels:2];
    AVAudioPCMBuffer *sound = [[AVAudioPCMBuffer alloc] initWithPCMFormat:format frameCapacity:48000];
    sound.frameLength = 48000;
    for (int i = 0; i < 48000; ++i) {
        float sample = 0.024f * sin(2*M_PI*997*i/48000);
        sound.floatChannelData[0][i] = sound.floatChannelData[1][i] = sample;
    }
    engine = [AVAudioEngine new];
    AVAudioPlayerNode *player = [AVAudioPlayerNode new];
    [engine attachNode:player];
    [engine connect:player to:engine.mainMixerNode format:format];
    [player scheduleBuffer:sound atTime:nil options:AVAudioPlayerNodeBufferLoops completionHandler:nil];
    NSError *error = nil;
    if (![engine startAndReturnError:&error]) {
        fprintf(stderr, "Test audio unavailable (%ld)\n", (long)error.code);
        exit(1);
    }
    [player play];
}

- (void)start:(BOOL)audio front:(BOOL)front {
    NSScreen *screen = NSScreen.screens.firstObject;
    CGFloat scale = screen.backingScaleFactor;
    NSRect frame = NSMakeRect(0, 0, 1440/scale, 952/scale);
    NSUInteger style = NSWindowStyleMaskTitled;
    window = [[NSWindow alloc] initWithContentRect:[NSWindow contentRectForFrameRect:frame styleMask:style]
                                          styleMask:style backing:NSBackingStoreBuffered defer:NO screen:screen];
    window.restorable = NO;
    window.title = @"Magister • capture cadence";
    window.ignoresMouseEvents = YES;
    [window center];
    window.contentView.wantsLayer = YES;
    CALayer *root = window.contentView.layer;
    CGFloat width = root.bounds.size.width;
    CGFloat height = root.bounds.size.height;
    root.backgroundColor = [NSColor colorWithSRGBRed:.035 green:.09 blue:.15 alpha:1].CGColor;
    label = [CATextLayer layer];
    label.frame = CGRectMake(0, .67*height, width, 64/scale);
    label.contentsScale = scale;
    label.fontSize = 46/scale;
    label.alignmentMode = kCAAlignmentCenter;
    [root addSublayer:label];
    // Decode the centre row as white reference, 16 bits LSB first, black reference.
    for (int i = 0; i < 18; ++i) {
        CALayer *cell = [CALayer layer];
        cell.frame = CGRectMake(i*width/18, height/2-45/scale, width/18, 90/scale);
        cell.backgroundColor = i ? NSColor.blackColor.CGColor : NSColor.whiteColor.CGColor;
        [root addSublayer:cell];
        if (i > 0 && i < 17) bits[i-1] = cell;
    }
    bar = [CALayer layer];
    bar.bounds = CGRectMake(0, 0, width/8, 60/scale);
    bar.backgroundColor = [NSColor colorWithSRGBRed:.08 green:.85 blue:.68 alpha:1].CGColor;
    [root addSublayer:bar];
    if (front) [window orderFrontRegardless];
    else [window orderBack:nil];
    if (audio) [self startTone];
    link = [screen displayLinkWithTarget:self selector:@selector(display:)];
    NSInteger rate = screen.maximumFramesPerSecond;
    if (rate > 0) link.preferredFrameRateRange = CAFrameRateRangeMake(rate, rate, rate);
    [link addToRunLoop:NSRunLoop.mainRunLoop forMode:NSRunLoopCommonModes];
}

- (void)display:(CADisplayLink *)clock {
    ++ticks;
    [CATransaction begin];
    [CATransaction setDisableActions:YES];
    label.string = [NSString stringWithFormat:@"FRAME    %06u", ticks];
    for (int i = 0; i < 16; ++i)
        bits[i].backgroundColor = (ticks & (1u<<i)) ? NSColor.whiteColor.CGColor : NSColor.blackColor.CGColor;
    CGSize size = window.contentView.bounds.size;
    bar.position = CGPointMake(size.width*(.5+.42*sin(2*M_PI*clock.timestamp/3)), .23*size.height);
    [CATransaction commit];
    if (ticks == 5) {
        printf("{\"pid\":%d,\"window\":%ld,\"displayHz\":%ld}\n", NSProcessInfo.processInfo.processIdentifier,
               (long)window.windowNumber, (long)window.screen.maximumFramesPerSecond);
        fflush(stdout);
    }
}
@end

int main(int argc, char **argv) {
    @autoreleasepool {
        NSApplication *app = NSApplication.sharedApplication;
        [app setActivationPolicy:NSApplicationActivationPolicyAccessory];
        Cadence *source = [Cadence new];
        [source start:argc > 1 && atoi(argv[1]) front:argc > 2 && atoi(argv[2])];
        // An orphaned fixture should stop generating the signal promptly.
        pid_t parent = getppid();
        [NSTimer scheduledTimerWithTimeInterval:1 repeats:YES block:^(NSTimer *__unused timer) {
            if (getppid() != parent) [app terminate:nil];
        }];
        [app run];
    }
}
