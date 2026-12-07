using System;
using System.Globalization;
using System.Text.RegularExpressions;

namespace Mymod.FM27;

// The identity key is always numeric. A display prefix alone never authorizes
// writing an r- portrait mapping.
internal static class PlayerId
{
    private static readonly Regex Label = new(@"\bID\s*[:：]\s*((?:r-)?[0-9]+)(?![\w.,，-])", RegexOptions.IgnoreCase);

    internal static string? Parse(string? value)
    {
        if (string.IsNullOrEmpty(value)) return null;
        value = value.Trim();
        if (value.StartsWith("r-", StringComparison.OrdinalIgnoreCase))
        {
            value = value[2..];
            if (value.Length == 0 || value[0] == '0') return null;
        }
        if (!long.TryParse(value, NumberStyles.None, CultureInfo.InvariantCulture, out var number) || number <= 0)
            return null;
        return value[0] == '0' ? number.ToString(CultureInfo.InvariantCulture) : value;
    }

    internal static string? FromLabel(string text) => Label.Match(text) is { Success: true } match
        ? Parse(match.Groups[1].Value) : null;

    internal static string? FromNewgen(string? address)
    {
        if (address == null || !address.StartsWith("newgen_", StringComparison.Ordinal)) return null;
        string id = address[7..];
        return AppearanceValues.CurrentResource(id, address) ? id : null;
    }
}
