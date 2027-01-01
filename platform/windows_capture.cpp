// Optional window-only capture for GPU-backed controls hidden from PrintWindow.
// One session per approved still or recording. No monitor fallback.
#include <windows.h>
#include <d3d11.h>
#include <dwmapi.h>
#include <winrt/Windows.Foundation.h>
#include <winrt/Windows.Graphics.Capture.h>
#include <winrt/Windows.Graphics.DirectX.Direct3D11.h>
#include <windows.graphics.capture.interop.h>
#include <windows.graphics.directx.direct3d11.interop.h>
#include <cstdint>
#include <cstring>
#include <memory>
#include "windows_audio.h"

using namespace winrt;
using namespace winrt::Windows::Graphics::Capture;
using namespace winrt::Windows::Graphics::DirectX;
using namespace winrt::Windows::Graphics::DirectX::Direct3D11;

struct WindowStream {
    HWND hwnd;
    DWORD pid;
    int width, height;
    RECT rect{}, visible{};
    winrt::Windows::Graphics::SizeInt32 size{};
    GraphicsCaptureItem item{nullptr};
    com_ptr<ID3D11Device> device;
    com_ptr<ID3D11DeviceContext> context;
    com_ptr<ID3D11Texture2D> stage;
    Direct3D11CaptureFramePool pool{nullptr};
    GraphicsCaptureSession session{nullptr};
    AppAudio audio;

    bool valid() const {
        DWORD owner = 0, affinity = 0;
        RECT current{};
        return hwnd && GetWindowThreadProcessId(hwnd, &owner) && owner == pid &&
            GetWindowRect(hwnd, &current) && EqualRect(&current, &rect) &&
            IsWindowVisible(hwnd) && !IsIconic(hwnd) &&
            GetWindowDisplayAffinity(hwnd, &affinity) && !affinity;
    }

    WindowStream(HWND window, DWORD process, int w, int h)
        : hwnd(window), pid(process), width(w), height(h) {
        if (width < 1 || height < 1 || static_cast<int64_t>(width)*height > 20000000 ||
            !GetWindowRect(hwnd, &rect) || !valid() || rect.right-rect.left != width ||
            rect.bottom-rect.top != height) throw hresult_invalid_argument();
        check_hresult(DwmGetWindowAttribute(hwnd, DWMWA_EXTENDED_FRAME_BOUNDS, &visible, sizeof visible));
        auto factory = get_activation_factory<GraphicsCaptureItem, IGraphicsCaptureItemInterop>();
        check_hresult(factory->CreateForWindow(hwnd, guid_of<GraphicsCaptureItem>(), put_abi(item)));
        size = item.Size();
        if (size.Width == width && size.Height == height) visible = rect;
        if (size.Width != visible.right-visible.left || size.Height != visible.bottom-visible.top ||
            visible.left < rect.left || visible.top < rect.top ||
            visible.right > rect.right || visible.bottom > rect.bottom) throw hresult_invalid_argument();
        check_hresult(D3D11CreateDevice(nullptr,D3D_DRIVER_TYPE_HARDWARE,nullptr,
            D3D11_CREATE_DEVICE_BGRA_SUPPORT,nullptr,0,D3D11_SDK_VERSION,device.put(),nullptr,context.put()));
        auto dxgi = device.as<IDXGIDevice>();
        com_ptr<IInspectable> inspectable;
        check_hresult(CreateDirect3D11DeviceFromDXGIDevice(dxgi.get(),inspectable.put()));
        pool = Direct3D11CaptureFramePool::CreateFreeThreaded(inspectable.as<IDirect3DDevice>(),
            DirectXPixelFormat::B8G8R8A8UIntNormalized, 3, size);
        session = pool.CreateCaptureSession(item);
        session.IsCursorCaptureEnabled(false);
        session.StartCapture();
    }

    ~WindowStream() {
        try { session.Close(); } catch (...) {}
        try { pool.Close(); } catch (...) {}
    }

    int read(BYTE* pixels, bool wait) {
        if (!pixels || !valid()) return 1;
        auto frame = pool.TryGetNextFrame();
        if (wait) {
            const auto start = GetTickCount64();
            while (!frame && GetTickCount64()-start < 1200) {
                Sleep(2);
                frame = pool.TryGetNextFrame();
            }
        }
        if (!frame) return 4;
        // Drain stale frames after an encoder stall. Keep the latest complete image.
        for (int i=0; i<2; ++i) {
            auto newer = pool.TryGetNextFrame();
            if (!newer) break;
            frame = std::move(newer);
        }
        if (frame.ContentSize().Width != size.Width || frame.ContentSize().Height != size.Height)
            return 3;
        auto access = frame.Surface().as<::Windows::Graphics::DirectX::Direct3D11::IDirect3DDxgiInterfaceAccess>();
        com_ptr<ID3D11Texture2D> surface;
        check_hresult(access->GetInterface(__uuidof(ID3D11Texture2D),surface.put_void()));
        D3D11_TEXTURE2D_DESC desc{};
        surface->GetDesc(&desc);
        if (desc.Width != static_cast<UINT>(size.Width) || desc.Height != static_cast<UINT>(size.Height)
            || desc.Format != DXGI_FORMAT_B8G8R8A8_UNORM) return 5;
        desc.Usage = D3D11_USAGE_STAGING;
        desc.BindFlags = desc.MiscFlags = 0;
        desc.CPUAccessFlags = D3D11_CPU_ACCESS_READ;
        if (!stage) check_hresult(device->CreateTexture2D(&desc,nullptr,stage.put()));
        context->CopyResource(stage.get(),surface.get());
        D3D11_MAPPED_SUBRESOURCE map{};
        check_hresult(context->Map(stage.get(),0,D3D11_MAP_READ,0,&map));
        for (int y=0; y<size.Height; ++y) {
            auto offset = (y+visible.top-rect.top)*width + visible.left-rect.left;
            std::memcpy(pixels+4*offset,static_cast<unsigned char*>(map.pData)+y*map.RowPitch,4*size.Width);
        }
        context->Unmap(stage.get(),0);
        return valid() ? 0 : 1;
    }
};

extern "C" __declspec(dllexport) int magister_capture_window(
    HWND hwnd, DWORD pid, int width, int height, BYTE* pixels) noexcept {
    try { return WindowStream(hwnd, pid, width, height).read(pixels, true); }
    catch (...) { return 6; }
}

extern "C" __declspec(dllexport) WindowStream* magister_video_open(
    HWND hwnd, DWORD pid, int width, int height) noexcept {
    try { return new WindowStream(hwnd, pid, width, height); }
    catch (...) { return nullptr; }
}

extern "C" __declspec(dllexport) int magister_video_read(WindowStream* stream, BYTE* pixels, int wait) noexcept {
    try { return stream->read(pixels, wait != 0); }
    catch (...) { return 6; }
}

extern "C" __declspec(dllexport) void magister_video_close(WindowStream* stream) noexcept {
    delete stream;
}

extern "C" __declspec(dllexport) HRESULT magister_audio_start(WindowStream* stream) noexcept {
    try {
        if (!stream->valid()) return E_ACCESSDENIED;
        stream->audio.open(stream->pid);
        if (!stream->valid()) return E_ACCESSDENIED;
        stream->audio.start();
        return S_OK;
    } catch (...) { return to_hresult(); }
}

extern "C" __declspec(dllexport) int magister_audio_read(
    WindowStream* stream, BYTE* buffer, UINT32 capacity, INT64* offset) noexcept {
    try { return static_cast<int>(stream->audio.packet(buffer, capacity, offset)); }
    catch (...) { return -1; }
}
