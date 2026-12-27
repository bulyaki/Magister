// Optional window-only capture for GPU-backed controls hidden from PrintWindow.
// No monitor fallback. A fresh session only lives for one approved observation.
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

using namespace winrt;
using namespace winrt::Windows::Graphics::Capture;
using namespace winrt::Windows::Graphics::DirectX;
using namespace winrt::Windows::Graphics::DirectX::Direct3D11;

extern "C" __declspec(dllexport) int magister_capture_window(
    HWND hwnd, DWORD pid, int width, int height, unsigned char* pixels) noexcept {
    try {
        DWORD owner = 0;
        RECT rect{}, visible{};
        if (!pixels || !hwnd || !GetWindowThreadProcessId(hwnd, &owner) || owner != pid ||
            !GetWindowRect(hwnd, &rect) || rect.right-rect.left != width ||
            rect.bottom-rect.top != height || width < 1 || height < 1 ||
            static_cast<int64_t>(width)*height > 20000000) return 1;
        if (FAILED(DwmGetWindowAttribute(hwnd, DWMWA_EXTENDED_FRAME_BOUNDS, &visible, sizeof visible))) return 2;
        auto factory = get_activation_factory<GraphicsCaptureItem, IGraphicsCaptureItemInterop>();
        GraphicsCaptureItem item{nullptr};
        check_hresult(factory->CreateForWindow(hwnd, guid_of<GraphicsCaptureItem>(), put_abi(item)));
        const auto size = item.Size();
        if (size.Width == width && size.Height == height) visible = rect;
        if (size.Width != visible.right-visible.left || size.Height != visible.bottom-visible.top ||
            visible.left < rect.left || visible.top < rect.top ||
            visible.right > rect.right || visible.bottom > rect.bottom) return 3;
        com_ptr<ID3D11Device> device;
        com_ptr<ID3D11DeviceContext> context;
        check_hresult(D3D11CreateDevice(nullptr,D3D_DRIVER_TYPE_HARDWARE,nullptr,
            D3D11_CREATE_DEVICE_BGRA_SUPPORT,nullptr,0,D3D11_SDK_VERSION,device.put(),nullptr,context.put()));
        auto dxgi = device.as<IDXGIDevice>();
        com_ptr<IInspectable> inspectable;
        check_hresult(CreateDirect3D11DeviceFromDXGIDevice(dxgi.get(),inspectable.put()));
        auto pool = Direct3D11CaptureFramePool::CreateFreeThreaded(inspectable.as<IDirect3DDevice>(),
            DirectXPixelFormat::B8G8R8A8UIntNormalized, 2, size);
        auto session = pool.CreateCaptureSession(item);
        session.IsCursorCaptureEnabled(false);
        session.StartCapture();
        Direct3D11CaptureFrame frame{nullptr};
        const auto start = GetTickCount64();
        while (!(frame = pool.TryGetNextFrame()) && GetTickCount64()-start < 1200) Sleep(2);
        if (!frame || frame.ContentSize().Width != size.Width || frame.ContentSize().Height != size.Height) {
            session.Close(); pool.Close(); return 4;
        }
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
        com_ptr<ID3D11Texture2D> stage;
        check_hresult(device->CreateTexture2D(&desc,nullptr,stage.put()));
        context->CopyResource(stage.get(),surface.get());
        D3D11_MAPPED_SUBRESOURCE map{};
        check_hresult(context->Map(stage.get(),0,D3D11_MAP_READ,0,&map));
        for (int y=0; y<size.Height; ++y) {
            auto offset = (y+visible.top-rect.top)*width + visible.left-rect.left;
            std::memcpy(pixels+4*offset,static_cast<unsigned char*>(map.pData)+y*map.RowPitch,4*size.Width);
        }
        context->Unmap(stage.get(),0);
        frame.Close(); session.Close(); pool.Close();
        return 0;
    } catch (...) { return 6; }
}
