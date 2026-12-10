using System;
using System.IO;

namespace Mymod.FM27;

internal static class PortraitPaths
{
    internal static string Pack(string? graphicsDir)
    {
        const string error = "后台未返回有效的 FM 本地 graphics 目录，已停止刷新头像。";
        if (string.IsNullOrEmpty(graphicsDir) || !Path.IsPathFullyQualified(graphicsDir) || graphicsDir[1] != ':')
            throw new InvalidDataException(error);
        string path = Path.TrimEndingDirectorySeparator(graphicsDir.Replace('/', '\\'));
        if (!Path.GetFileName(path).Equals("graphics", StringComparison.OrdinalIgnoreCase))
            throw new InvalidDataException(error);
        var invalid = Path.GetInvalidFileNameChars();
        foreach (string part in path[3..].Split('\\'))
            if (part.Length == 0 || part.EndsWith('.') || part.EndsWith(' ') || part.IndexOfAny(invalid) >= 0)
                throw new InvalidDataException(error);
        return Path.Combine(path, "MymodPortraits");
    }
}
