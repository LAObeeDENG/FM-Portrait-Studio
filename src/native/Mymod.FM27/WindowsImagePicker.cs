using System;
using System.ComponentModel;
using System.IO;
using System.Runtime.InteropServices;
using System.Threading;
using System.Threading.Tasks;

namespace Mymod.FM27;

internal sealed record SelectedImage(string Name, byte[] Bytes)
{
    internal object Payload() => new { filename = Name, image_base64 = Convert.ToBase64String(Bytes) };
}

internal static class WindowsImagePicker
{
    [StructLayout(LayoutKind.Sequential, CharSet = CharSet.Unicode)]
    private struct OpenFile
    {
        public int Size;
        public IntPtr Owner, Instance;
        public string Filter;
        public IntPtr CustomFilter;
        public int MaxCustomFilter, FilterIndex;
        public IntPtr File;
        public int MaxFile;
        public IntPtr FileTitle;
        public int MaxFileTitle;
        public string? InitialDir;
        public string Title;
        public int Flags;
        public short FileOffset, ExtensionOffset;
        public IntPtr DefaultExtension, CustomData, Hook, Template, Reserved;
        public int ReservedSize, FlagsEx;
    }

    [DllImport("comdlg32", CharSet = CharSet.Unicode, ExactSpelling = true)]
    private static extern bool GetOpenFileNameW(ref OpenFile dialog);
    [DllImport("comdlg32")] private static extern int CommDlgExtendedError();
    [DllImport("user32")] private static extern IntPtr GetActiveWindow();

    internal static Task<SelectedImage?> Choose(string title)
    {
        if (!OperatingSystem.IsWindows()) throw new PlatformNotSupportedException("文件选择需要 Windows。");
        var owner = GetActiveWindow();
        var done = new TaskCompletionSource<SelectedImage?>(TaskCreationOptions.RunContinuationsAsynchronously);
        var thread = new Thread(() =>
        {
            try { done.SetResult(ChooseOnDialogThread(owner, title)); }
            catch (Exception error) { done.SetException(error); }
        }) { IsBackground = true, Name = "FM portrait image picker" };
        thread.SetApartmentState(ApartmentState.STA);
        thread.Start();
        return done.Task;
    }

    private static SelectedImage? ChooseOnDialogThread(IntPtr owner, string title)
    {
        const int maxChars = 32768;
        var buffer = Marshal.AllocHGlobal(maxChars * sizeof(char));
        try
        {
            Marshal.WriteInt16(buffer, 0);
            var dialog = new OpenFile { Size = Marshal.SizeOf<OpenFile>(), Owner = owner,
                Filter = "图片 (PNG, JPEG, WebP)\0*.png;*.jpg;*.jpeg;*.webp\0\0", FilterIndex = 1,
                File = buffer, MaxFile = maxChars, Title = title,
                Flags = 0x80000 | 0x1000 | 0x800 | 0x8 | 0x02000000 }; // Explorer, file/path exist, no chdir, no recent
            if (!GetOpenFileNameW(ref dialog))
            {
                int error = CommDlgExtendedError();
                if (error != 0) throw new Win32Exception(error, $"文件选择窗口错误 (0x{error:X})。");
                return null;
            }
            string path = Marshal.PtrToStringUni(buffer)!;
            using var stream = File.OpenRead(path);
            if (stream.Length is <= 0 or > 16 * 1024 * 1024) throw new IOException("请选择 16 MiB 以内的单张图片。");
            using var reader = new BinaryReader(stream);
            return new SelectedImage(Path.GetFileName(path), reader.ReadBytes((int)stream.Length));
        }
        finally { Marshal.FreeHGlobal(buffer); }
    }
}
