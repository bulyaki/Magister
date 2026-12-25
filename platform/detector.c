// Lightweight CPU interface to the installed ONNX Runtime. The caller keeps
// the runtime library loaded and supplies a verified Aether v6 Nano model.
#include "third_party/onnxruntime/onnxruntime_c_api.h"
#include <math.h>

typedef struct {
    const OrtApi *api;
    OrtEnv *env;
    OrtSession *session;
    OrtMemoryInfo *memory;
} Detector;

#define TRY(expr) do { status = (expr); if (status) goto cleanup; } while (0)

void detector_free(Detector *d) {
    if (!d) return;
    if (d->session) d->api->ReleaseSession(d->session);
    if (d->memory) d->api->ReleaseMemoryInfo(d->memory);
    if (d->env) d->api->ReleaseEnv(d->env);
    free(d);
}

Detector *detector_from_bytes(const OrtApiBase *base, const void *model, size_t length, int threads) {
    const OrtApi *api = base->GetApi(ORT_API_VERSION);
    if (!api) return NULL;
    Detector *d = calloc(1, sizeof(*d));
    if (!d) return NULL;
    d->api = api;
    OrtSessionOptions *opts = NULL;
    OrtStatus *status = NULL;
    TRY(api->CreateEnv(ORT_LOGGING_LEVEL_ERROR, "magister", &d->env));
    TRY(api->CreateSessionOptions(&opts));
    TRY(api->SetSessionGraphOptimizationLevel(opts, ORT_DISABLE_ALL));
    TRY(api->SetIntraOpNumThreads(opts, threads));
    TRY(api->AddSessionConfigEntry(opts, "session.intra_op.allow_spinning", "0"));
    TRY(api->CreateCpuMemoryInfo(OrtArenaAllocator, OrtMemTypeDefault, &d->memory));
    TRY(api->CreateSessionFromArray(d->env, model, length, opts, &d->session));
cleanup:
    if (opts) api->ReleaseSessionOptions(opts);
    if (status) {
        api->ReleaseStatus(status);
        detector_free(d);
        return NULL;
    }
    return d;
}

// Supply all output storage and shapes. ORT rejects a model whose output
// signature does not fit, without copying untrusted lengths to the caller.
int detector_run(Detector *d, const uint8_t *rgb, size_t bytes, int w, int h,
                 int cw, int ch, float gamma, float *out, size_t count) {
    if (!d || !rgb || !out || count != 180*5 || w < 1 || h < 1 ||
        cw < w || ch < h || cw > 640 || ch > 640 || bytes != (size_t)w*h*3)
        return 0;
    const OrtApi *api = d->api;
    const size_t plane = (size_t)cw * ch;
    float *data = malloc(3*plane*sizeof(float));
    if (!data) return 0;
    float lut[256];
    for (int i = 0; i < 256; ++i)
        lut[i] = gamma == 1 ? i / 255.f : powf(i / 255.f, gamma);
    for (size_t i = 0; i < 3*plane; ++i) data[i] = 114.f/255.f;
    for (int y = 0; y < h; ++y) {
        size_t pos = (y+(ch-h)/2)*cw+(cw-w)/2;
        for (int x = 0; x < w; ++x, ++pos) {
            data[pos] = lut[*rgb++];
            data[plane+pos] = lut[*rgb++];
            data[2*plane+pos] = lut[*rgb++];
        }
    }
    const int64_t shape[] = {1,3,ch,cw}, scores[] = {1,180,1}, boxes[] = {1,180,4};
    const char *inputs[] = {"pixel_values"}, *outputs[] = {"logits","pred_boxes"};
    OrtStatus *status = NULL;
    OrtValue *input = NULL, *result[2] = {NULL, NULL};
    const ONNXTensorElementDataType type = ONNX_TENSOR_ELEMENT_DATA_TYPE_FLOAT;
    TRY(api->CreateTensorWithDataAsOrtValue(d->memory, data, 3*plane*sizeof(float), shape, 4, type, &input));
    TRY(api->CreateTensorWithDataAsOrtValue(d->memory, out, 180*sizeof(float), scores, 3, type, &result[0]));
    TRY(api->CreateTensorWithDataAsOrtValue(d->memory, out+180, 720*sizeof(float), boxes, 3, type, &result[1]));
    const OrtValue *values[] = {input};
    TRY(api->Run(d->session, NULL, inputs, values, 1, outputs, 2, result));
cleanup:
    if (input) api->ReleaseValue(input);
    for (int i = 0; i < 2; ++i)
        if (result[i]) api->ReleaseValue(result[i]);
    free(data);
    if (status) {
        api->ReleaseStatus(status);
        return 0;
    }
    return 1;
}
