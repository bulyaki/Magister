// Included by ax.m. One recorder per dedicated process, always a single window.
// All sample and writer state lives on one serial queue. Only the lifecycle
// flags cross threads. Keep app audio in the original host-clock time domain.
#import <AVFoundation/AVFoundation.h>
#import <CoreVideo/CoreVideo.h>

typedef struct {
    int64_t frames, samples, sourceFrames, audioSamples;
    double maxGapMs;
} MagisterStats;

#if __MAC_OS_X_VERSION_MAX_ALLOWED >= 150000
API_AVAILABLE(macos(15.0))
@interface MagisterRecording : NSObject <SCStreamOutput, SCStreamDelegate> {
    AVAssetWriter *writer;
    AVAssetWriterInput *video, *audio;
    AVAssetWriterInputPixelBufferAdaptor *adaptor;
    id held;
    CMTime origin, previous;
    MagisterStats stats;
    int rate;
    BOOL ending;
    dispatch_source_t clock;
}
@property(atomic) BOOL failed;
@property(atomic) BOOL started;
@property(atomic) BOOL finished;
@property(nonatomic,strong) SCStream *stream;
@property(nonatomic,strong) dispatch_queue_t queue;
- (BOOL)open:(NSURL *)url width:(int)width height:(int)height fps:(int)fps sound:(BOOL)sound;
- (void)finish:(CMTime)end;
- (MagisterStats)statistics;
@end

@implementation MagisterRecording
- (BOOL)open:(NSURL *)url width:(int)w height:(int)h fps:(int)fps sound:(BOOL)sound {
    rate = fps;
    self.queue = dispatch_queue_create("com.codeproquo.magister.frames",
        dispatch_queue_attr_make_with_qos_class(DISPATCH_QUEUE_SERIAL, QOS_CLASS_USER_INITIATED, 0));
    writer = [[AVAssetWriter alloc] initWithURL:url fileType:AVFileTypeMPEG4 error:NULL];
    NSDictionary *compression = @{
        AVVideoExpectedSourceFrameRateKey:@(fps),
        AVVideoAllowFrameReorderingKey:@NO,
        AVVideoMaxKeyFrameIntervalKey:@(fps*2),
        AVVideoAverageBitRateKey:@(MIN(80000000LL, MAX(2000000LL, (int64_t)w*h*fps/6)))
    };
    NSDictionary *settings = @{AVVideoCodecKey:AVVideoCodecTypeH264,
        AVVideoWidthKey:@(w), AVVideoHeightKey:@(h), AVVideoCompressionPropertiesKey:compression};
    video = [AVAssetWriterInput assetWriterInputWithMediaType:AVMediaTypeVideo outputSettings:settings];
    video.expectsMediaDataInRealTime = YES;
    video.mediaTimeScale = 60000;
    if (![writer canAddInput:video]) return NO;
    [writer addInput:video];
    adaptor = [AVAssetWriterInputPixelBufferAdaptor assetWriterInputPixelBufferAdaptorWithAssetWriterInput:video
        sourcePixelBufferAttributes:nil];
    if (sound) {
        NSDictionary *format = @{AVFormatIDKey:@(kAudioFormatMPEG4AAC), AVSampleRateKey:@48000,
            AVNumberOfChannelsKey:@2, AVEncoderBitRateKey:@192000};
        audio = [AVAssetWriterInput assetWriterInputWithMediaType:AVMediaTypeAudio outputSettings:format];
        audio.expectsMediaDataInRealTime = YES;
        if (![writer canAddInput:audio]) return NO;
        [writer addInput:audio];
    }
    return [writer startWriting];
}

- (BOOL)ready:(AVAssetWriterInput *)input {
    // Bound encoder pressure. Never publish a partial timeline after timeout.
    for (int i=0; i<200 && writer.status == AVAssetWriterStatusWriting; ++i) {
        if (input.readyForMoreMediaData) return YES;
        [NSThread sleepForTimeInterval:.001];
    }
    return NO;
}

- (void)emit {
    CMTime pts = CMTimeAdd(origin, CMTimeMake(stats.frames, rate));
    if (![self ready:video] || ![adaptor appendPixelBuffer:(__bridge CVPixelBufferRef)held
                                            withPresentationTime:pts]) {
        self.failed = YES;
        return;
    }
    ++stats.frames;
}

- (void)fillTo:(int64_t)limit {
    if (limit - stats.frames > 3*rate) {
        self.failed = YES;
        return;
    }
    while (!self.failed && stats.frames < limit) [self emit];
}

- (void)startClock {
    // ScreenCaptureKit can go idle for seconds on a static window. Keep the
    // writer moving, leaving a short reorder margin for compositor latency.
    clock = dispatch_source_create(DISPATCH_SOURCE_TYPE_TIMER, 0, 0, self.queue);
    dispatch_source_set_timer(clock, dispatch_time(DISPATCH_TIME_NOW, NSEC_PER_SEC/10),
                              NSEC_PER_SEC/10, NSEC_PER_MSEC);
    __weak MagisterRecording *weakSelf = self;
    dispatch_source_set_event_handler(clock, ^{
        @autoreleasepool {
            MagisterRecording *rec = weakSelf;
            if (rec && !rec->ending && !rec.failed) {
                CMTime now = CMClockGetTime(CMClockGetHostTimeClock());
                double elapsed = CMTimeGetSeconds(CMTimeSubtract(now, rec->origin));
                [rec fillTo:(int64_t)floor((elapsed-.10)*rec->rate)];
            }
        }
    });
    dispatch_resume(clock);
}

- (void)stream:(SCStream *)stream didOutputSampleBuffer:(CMSampleBufferRef)sample
        ofType:(SCStreamOutputType)type {
    @autoreleasepool {
        if (ending || self.failed || !CMSampleBufferIsValid(sample) || !CMSampleBufferDataIsReady(sample)) return;
        CMTime pts = CMSampleBufferGetPresentationTimeStamp(sample);
        if (!CMTIME_IS_NUMERIC(pts)) return;
        if (type == SCStreamOutputTypeAudio) {
            if (!audio || !held || CMTimeCompare(pts, origin) < 0) return;
            if (![self ready:audio] || ![audio appendSampleBuffer:sample]) self.failed = YES;
            else stats.audioSamples += CMSampleBufferGetNumSamples(sample);
            return;
        }
        if (type != SCStreamOutputTypeScreen) return;
        NSArray *attachments = (__bridge NSArray *)CMSampleBufferGetSampleAttachmentsArray(sample, false);
        NSNumber *state = attachments.firstObject[SCStreamFrameInfoStatus];
        CVPixelBufferRef pixels = CMSampleBufferGetImageBuffer(sample);
        if (!state || state.integerValue != SCFrameStatusComplete || !pixels) return;
        if (!held) {
            // The initial still can predate the first callback (and audio)
            // by several refreshes. Start at receipt on the same host clock.
            CMTime now = CMClockGetTime(CMClockGetHostTimeClock());
            origin = CMTimeConvertScale(CMTimeMaximum(pts, now), 60000, kCMTimeRoundingMethod_Default);
            [writer startSessionAtSourceTime:origin];
            [self startClock];
        } else {
            double gap = CMTimeGetSeconds(CMTimeSubtract(pts, previous));
            if (gap <= 0) return;
            stats.maxGapMs = MAX(stats.maxGapMs, gap*1000);
        }
        ++stats.sourceFrames;
        previous = pts;
        double tick = CMTimeGetSeconds(CMTimeSubtract(pts, origin))*rate;
        int64_t index = held ? llround(tick) : 0;
        if (index < stats.frames) return;
        [self fillTo:index];
        if (self.failed) return;
        held = (__bridge id)pixels;
        [self emit];
        if (!self.failed) {
            ++stats.samples;
            self.started = YES;
        }
    }
}

- (void)stream:(SCStream *)stream didStopWithError:(NSError *)error { self.failed = YES; }

- (void)finish:(CMTime)end {
    if (ending) return;
    ending = YES;
    if (clock) dispatch_source_cancel(clock);
    if (held) [self fillTo:llround(CMTimeGetSeconds(CMTimeSubtract(end, origin))*rate)];
    held = nil;
    if (!stats.frames || (audio && !stats.audioSamples) || self.failed) {
        self.failed = YES;
        [writer cancelWriting];
        return;
    }
    [writer endSessionAtSourceTime:CMTimeAdd(origin, CMTimeMake(stats.frames, rate))];
    [video markAsFinished];
    [audio markAsFinished];
    [writer finishWritingWithCompletionHandler:^{
        if (self->writer.status != AVAssetWriterStatusCompleted) self.failed = YES;
        self.finished = YES;
    }];
}
- (MagisterStats)statistics { return stats; }
@end

static MagisterRecording *take API_AVAILABLE(macos(15.0));
static BOOL awaitRecording(MagisterRecording *rec, BOOL starting) API_AVAILABLE(macos(15.0)) {
    NSTimeInterval until = NSProcessInfo.processInfo.systemUptime + 6;
    while (!rec.failed && NSProcessInfo.processInfo.systemUptime < until) {
        if (starting ? rec.started : rec.finished) return YES;
        CFRunLoopRunInMode(kCFRunLoopDefaultMode, .005, false);
    }
    return NO;
}
#endif

bool magister_record_begin(CGWindowID handle, const char *path, int fps, int width, int height, bool sound) {
#if __MAC_OS_X_VERSION_MAX_ALLOWED >= 150000
    @autoreleasepool {
        if (@available(macOS 15.0, *)) {
            if (take || !path || !handle || !magister_alive() || !CGPreflightScreenCaptureAccess()
                    || fps < 1 || fps > 60 || width < 1 || height < 1 ||
                    (int64_t)width*height > 20000000) return false;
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
            // Sample above the output rate. A 144 Hz display otherwise supplies
            // only one frame per three refreshes for a 60 Hz request.
            config.minimumFrameInterval = fps > 30 ? kCMTimeZero : CMTimeMake(1, fps);
            config.queueDepth = 8;
            config.pixelFormat = kCVPixelFormatType_420YpCbCr8BiPlanarVideoRange;
            config.capturesAudio = sound;
            config.captureMicrophone = NO;
            config.sampleRate = 48000;
            config.channelCount = 2;
            MagisterRecording *rec = [MagisterRecording new];
            NSURL *file = [NSURL fileURLWithPath:[NSString stringWithUTF8String:path]];
            if (![rec open:file width:width height:height fps:fps sound:sound]) return false;
            rec.stream = [[SCStream alloc] initWithFilter:filter configuration:config delegate:rec];
            NSError *error = nil;
            if (![rec.stream addStreamOutput:rec type:SCStreamOutputTypeScreen sampleHandlerQueue:rec.queue error:&error]
                || (sound && ![rec.stream addStreamOutput:rec type:SCStreamOutputTypeAudio
                    sampleHandlerQueue:rec.queue error:&error])) return false;
            take = rec;
            [rec.stream startCaptureWithCompletionHandler:^(NSError *err) {
                if (err) rec.failed = YES;
            }];
            return awaitRecording(rec, YES);
        }
    }
#endif
    return false;
}

bool magister_record_alive(void) {
#if __MAC_OS_X_VERSION_MAX_ALLOWED >= 150000
    if (@available(macOS 15.0, *)) return take && !take.failed;
#endif
    return false;
}

bool magister_record_end(MagisterStats *out) {
#if __MAC_OS_X_VERSION_MAX_ALLOWED >= 150000
    @autoreleasepool {
        if (@available(macOS 15.0, *)) {
            MagisterRecording *rec = take;
            if (!rec || !out) return false;
            CMTime end = CMClockGetTime(CMClockGetHostTimeClock());
            [rec.stream stopCaptureWithCompletionHandler:^(NSError *err) {
                if (err) rec.failed = YES;
                dispatch_async(rec.queue, ^{ [rec finish:end]; });
            }];
            BOOL ok = awaitRecording(rec, NO);
            if (ok) *out = rec.statistics;
            take = nil;
            return ok;
        }
    }
#endif
    return false;
}
