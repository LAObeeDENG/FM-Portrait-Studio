// RGBA PNG encoding adapted from RegenerateFM.Core/Png.cs, Rob Macrae,
// 6a0a4f57, GPL-3.0-or-later. Only the portrait encoder is needed here.
using System;
using System.Buffers.Binary;
using System.IO;
using System.IO.Compression;
using System.Text;

namespace Mymod.FM27;

internal static class PortraitPng
{
    internal static byte[] Encode(byte[] bottomUpRgba, int width, int height)
    {
        using var compressed = new MemoryStream();
        int stride = checked(width * 4);
        if (width <= 0 || height <= 0 || bottomUpRgba.Length != checked(stride * height))
            throw new ArgumentException("原头像像素尺寸不匹配。");
        using (var zlib = new ZLibStream(compressed, CompressionLevel.Fastest, leaveOpen: true))
        {
            for (int row = height - 1; row >= 0; row--)
            {
                zlib.WriteByte(0); // PNG filter: None
                zlib.Write(bottomUpRgba, row * stride, stride);
            }
        }
        var header = new byte[13];
        BinaryPrimitives.WriteInt32BigEndian(header.AsSpan(0, 4), width);
        BinaryPrimitives.WriteInt32BigEndian(header.AsSpan(4, 4), height);
        header[8] = 8; // bit depth
        header[9] = 6; // RGBA
        using var png = new MemoryStream();
        png.Write(new byte[] { 137, 80, 78, 71, 13, 10, 26, 10 });
        WriteChunk(png, "IHDR", header);
        WriteChunk(png, "IDAT", compressed.ToArray());
        WriteChunk(png, "IEND", Array.Empty<byte>());
        return png.ToArray();
    }

    private static void WriteChunk(Stream png, string type, byte[] data)
    {
        var chunk = new byte[12 + data.Length];
        BinaryPrimitives.WriteInt32BigEndian(chunk, data.Length);
        Encoding.ASCII.GetBytes(type, 0, 4, chunk, 4);
        Buffer.BlockCopy(data, 0, chunk, 8, data.Length);
        uint crc = 0xffffffff;
        for (int i = 4; i < data.Length + 8; i++)
        {
            crc ^= chunk[i];
            for (int bit = 0; bit < 8; bit++)
                crc = (crc >> 1) ^ (0xedb88320u & (uint)-(int)(crc & 1));
        }
        BinaryPrimitives.WriteUInt32BigEndian(chunk.AsSpan(8 + data.Length), ~crc);
        png.Write(chunk);
    }
}
