using System;
using System.Globalization;

namespace Mymod.FM27;

// Hidden newgen controls rule out a stock photo. Only a unique visible one
// can supply appearance data or a reference texture.
internal struct PortraitSelection<T> where T : class
{
    private T? _stock, _newgen;
    private int _visible;
    private bool _hasNewgen;
    internal bool NeedsLookup => _stock == null && _newgen == null;
    internal bool Conflict => _hasNewgen && (_visible == 0 || (_visible > 1 && _stock != null));
    // All newgen controls passed here have the exact same current-player address.
    internal T? MappingImage => Conflict ? null : _newgen ?? _stock;
    internal T? Image => _visible > 1 ? null : MappingImage;

    // Keep the existing precedence of a single visible newgen over a stock placeholder.
    internal bool ConflictsWith(bool newgenTarget) =>
        newgenTarget ? _stock != null && _visible != 1 : _hasNewgen;

    internal void AddStock(T image)
    {
        _stock ??= image;
    }

    internal void AddNewgen(T? visible)
    {
        _hasNewgen = true;
        if (visible == null) return;
        _visible++;
        _newgen ??= visible;
    }
}

// Pure checks and display text for the public FM27 portrait data. Unknown enum
// names (including numeric fallbacks from Enum.ToString) do not yield a fact.
internal static class AppearanceValues
{
    internal static bool MaleRegistry(string name) =>
        name is "PlayerPortraitRenderMale_HairRegistry" or "PlayerPortraitRenderMale_HairRegistry_Update2";

    internal static bool CurrentResource(string id, string? address) =>
        long.TryParse(id, NumberStyles.None, CultureInfo.InvariantCulture, out var number) && number > 0 &&
        id == number.ToString(CultureInfo.InvariantCulture) && address == "newgen_" + id;

    internal static bool MatchesId(string id, string? candidate) => candidate == id || candidate == "newgen_" + id;

    internal static bool CanDecode(string id, string? address, string? key, string? requestedId,
        bool sameTexture, string? description) =>
        CurrentResource(id, address) && MatchesId(id, key) && MatchesId(id, requestedId) &&
        sameTexture && !string.IsNullOrWhiteSpace(description);

    internal static int? HeightCm(float metres)
    {
        if (!float.IsFinite(metres) || metres <= 0 || metres > 2.60f) return null;
        int cm = (int)Math.Round(metres * 100d, MidpointRounding.AwayFromZero);
        return cm > 0 ? cm : null;
    }

    internal static int? WeightKg(int kilos) => kilos is > 0 and <= 350 ? kilos : null;

    internal static string? EyeColour(string value) => value switch
    {
        "Amber" => "琥珀色", "Black" => "黑色", "Blue" => "蓝色", "Brown" => "棕色",
        "Green" => "绿色", "Grey" => "灰色", "Hazel" => "榛色", "LightBlue" => "浅蓝色",
        "LightGreen" => "浅绿色", _ => null
    };

    internal static string? HairLength(string value) => value switch
    {
        "Bald" => "光头", "Short" => "短发", "Medium" => "中等长度", "Long" => "长发", _ => null
    };

    internal static string? FacialHair(string value) => value switch
    {
        "None" => "无胡须", "Stubble" => "短胡茬", "Medium" => "中等长度胡须", "Long" => "长胡须", _ => null
    };

    internal static string? HairColour(int index, string length) =>
        length is "Short" or "Medium" or "Long" ? NaturalHairColour(index) : null;

    internal static string? FacialHairColour(int index, string style) =>
        style is "Stubble" or "Medium" or "Long" ? NaturalHairColour(index) : null;

    // FM27 27.1.1 HairLit, CLZ_HAIR_NATURAL_LUT slice 0, columns 0–8.
    // Test the original Int32; other columns and custom colours have no verified name.
    private static string? NaturalHairColour(int index) => index switch
    {
        0 => "黑色", 1 => "金色", 2 => "棕色", 3 => "灰色", 4 => "浅金色",
        5 => "浅棕色", 6 => "红色", 7 => "赤褐色", 8 => "白色", _ => null
    };

    internal static string? SkinDetails(string value) => value switch
    {
        "Freckles" => "面部雀斑", "LargeFreckles" => "面部较大的雀斑", "Moles" => "面部有痣",
        "SunSpots" => "面部晒斑", "PortWineStain" or "PortWineStain2" => "面部红色胎记",
        "Vitiligo" => "面部局部色素较浅的斑块", "Acne1" or "Acne2" or "Acne3" => "面部有痘点", _ => null
    };

    // RegenerateFM at 6a0a4f57, Prompts.SkinTones + SkinToneWords. Render the
    // game's palette labels as approximate shades without deriving ancestry.
    internal static string? SkinColour(string value) => value switch
    {
        "White1" or "White2" => "白皙肤色", "White3" or "White4" or "White5" => "浅肤色",
        "Latin1" or "Latin2" => "浅橄榄色肤色", "Latin3" or "Latin4" or "Latin5" => "橄榄色肤色",
        "Latin6" or "Latin7" => "棕褐色肤色", "African1" or "African2" => "浅棕色肤色",
        "African3" or "African4" => "中等棕色肤色", "African5" or "African6" => "棕色肤色",
        "African7" or "African8" => "深棕色肤色", _ => null
    };
}
