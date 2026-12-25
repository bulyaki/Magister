using System;
using System.Runtime.InteropServices;
using System.Text.Json;
using Microsoft.Win32.SafeHandles;

namespace Magister;

/// <summary>One synchronous publisher for an approved application surface.</summary>
public sealed class MagisterPublisher : IDisposable
{
    private const string Library = "magister_sdk";
    private readonly PublisherHandle handle;

    public MagisterPublisher(string directory)
    {
        ArgumentNullException.ThrowIfNull(directory);
        if (directory.Contains('\0')) throw new ArgumentException("Invalid directory", nameof(directory));
        handle = magister_open(directory);
        if (handle.IsInvalid) throw new InvalidOperationException("Cannot open Magister publisher");
    }

    public long Seed(int width, int height, object children) =>
        Committed(magister_seed(handle, JsonSerializer.Serialize(new { size = new[] { width, height }, children })));

    public long Patch(long baseSequence, object edits) =>
        Committed(magister_patch(handle, baseSequence, JsonSerializer.Serialize(edits)));

    public void Heartbeat()
    {
        if (magister_heartbeat(handle) != 1) throw new InvalidOperationException("Magister heartbeat failed");
    }

    public void Dispose() => handle.Dispose();

    private static long Committed(long sequence) => sequence > 0 ? sequence :
        throw new InvalidOperationException("Magister rejected the update");

    // P/Invoke holds a reference throughout each call, even if Dispose races with it.
    private sealed class PublisherHandle : SafeHandleZeroOrMinusOneIsInvalid
    {
        public PublisherHandle() : base(true) { }
        protected override bool ReleaseHandle()
        {
            magister_close(handle);
            return true;
        }
    }

    [DllImport(Library, CallingConvention = CallingConvention.Cdecl)]
    private static extern PublisherHandle magister_open([MarshalAs(UnmanagedType.LPUTF8Str)] string directory);
    [DllImport(Library, CallingConvention = CallingConvention.Cdecl)]
    private static extern long magister_seed(PublisherHandle handle, [MarshalAs(UnmanagedType.LPUTF8Str)] string json);
    [DllImport(Library, CallingConvention = CallingConvention.Cdecl)]
    private static extern long magister_patch(PublisherHandle handle, long sequence, [MarshalAs(UnmanagedType.LPUTF8Str)] string json);
    [DllImport(Library, CallingConvention = CallingConvention.Cdecl)]
    private static extern int magister_heartbeat(PublisherHandle handle);
    [DllImport(Library, CallingConvention = CallingConvention.Cdecl)]
    private static extern void magister_close(IntPtr handle);
}
