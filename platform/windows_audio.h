// WASAPI process loopback. Never open the default endpoint or a microphone.
#pragma once
#include <audioclient.h>
#include <mmdeviceapi.h>
#include <audioclientactivationparams.h>
#pragma comment(lib, "mmdevapi.lib")

struct Activation : winrt::implements<Activation, IActivateAudioInterfaceCompletionHandler> {
    winrt::handle ready{CreateEventW(nullptr, TRUE, FALSE, nullptr)};
    HRESULT __stdcall ActivateCompleted(IActivateAudioInterfaceAsyncOperation*) noexcept override {
        return SetEvent(ready.get()) ? S_OK : HRESULT_FROM_WIN32(GetLastError());
    }
};

struct AppAudio {
    winrt::com_ptr<IAudioClient> client;
    winrt::com_ptr<IAudioCaptureClient> capture;
    INT64 origin = 0;

    void open(DWORD pid) {
        AUDIOCLIENT_ACTIVATION_PARAMS params{};
        params.ActivationType = AUDIOCLIENT_ACTIVATION_TYPE_PROCESS_LOOPBACK;
        params.ProcessLoopbackParams.TargetProcessId = pid;
        params.ProcessLoopbackParams.ProcessLoopbackMode = PROCESS_LOOPBACK_MODE_INCLUDE_TARGET_PROCESS_TREE;
        PROPVARIANT blob{};
        blob.vt = VT_BLOB;
        blob.blob = {sizeof params, reinterpret_cast<BYTE*>(&params)};
        auto callback = winrt::make_self<Activation>();
        winrt::check_bool(static_cast<bool>(callback->ready));
        winrt::com_ptr<IActivateAudioInterfaceAsyncOperation> operation;
        winrt::check_hresult(ActivateAudioInterfaceAsync(VIRTUAL_AUDIO_DEVICE_PROCESS_LOOPBACK,
            __uuidof(IAudioClient), &blob, callback.get(), operation.put()));
        if (WaitForSingleObject(callback->ready.get(), 3000) != WAIT_OBJECT_0)
            throw winrt::hresult_error(HRESULT_FROM_WIN32(ERROR_TIMEOUT));
        HRESULT status{};
        winrt::com_ptr<::IUnknown> result;
        winrt::check_hresult(operation->GetActivateResult(&status, result.put()));
        winrt::check_hresult(status);
        client = result.as<IAudioClient>();
        WAVEFORMATEX pcm{WAVE_FORMAT_PCM, 2, 48000, 192000, 4, 16, 0};
        winrt::check_hresult(client->Initialize(AUDCLNT_SHAREMODE_SHARED,
            AUDCLNT_STREAMFLAGS_LOOPBACK | AUDCLNT_STREAMFLAGS_AUTOCONVERTPCM |
            AUDCLNT_STREAMFLAGS_SRC_DEFAULT_QUALITY, 10000000, 0, &pcm, nullptr));
        winrt::check_hresult(client->GetService(__uuidof(IAudioCaptureClient), capture.put_void()));
    }

    void start() {
        // WASAPI reports the first sample's performance counter in 100 ns units.
        LARGE_INTEGER ticks{}, frequency{};
        QueryPerformanceFrequency(&frequency);
        QueryPerformanceCounter(&ticks);
        origin = static_cast<INT64>(ticks.QuadPart * 1e7 / frequency.QuadPart);
        winrt::check_hresult(client->Start());
    }

    UINT32 packet(BYTE* buffer, UINT32 capacity, INT64* offset) {
        BYTE* data = nullptr;
        UINT32 frames = 0;
        DWORD flags = 0;
        UINT64 qpc = 0;
        auto hr = capture->GetBuffer(&data, &frames, &flags, nullptr, &qpc);
        if (hr == AUDCLNT_S_BUFFER_EMPTY) return 0;
        winrt::check_hresult(hr);
        bool silent = (flags & AUDCLNT_BUFFERFLAGS_SILENT) != 0;
        bool valid = frames <= capacity && (data || silent);
        if (valid) {
            if (silent) std::memset(buffer, 0, frames * 4);
            else std::memcpy(buffer, data, frames * 4);
        }
        winrt::check_hresult(capture->ReleaseBuffer(frames));
        if (!valid) throw winrt::hresult_invalid_argument();
        *offset = qpc && !(flags & AUDCLNT_BUFFERFLAGS_TIMESTAMP_ERROR)
            ? (static_cast<INT64>(qpc) - origin) * 48000 / 10000000 : -1;
        return frames;
    }

    ~AppAudio() { if (client && origin) client->Stop(); }
};
