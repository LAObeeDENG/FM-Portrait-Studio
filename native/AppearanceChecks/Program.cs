using System;
using System.Buffers.Binary;
using System.IO;
using System.IO.Compression;
using Mymod.FM27;

int checks = 0;
void Equal<T>(string check, T actual, T expected)
{
    if (!Equals(actual, expected)) throw new InvalidOperationException($"{check}: {actual} != {expected}");
    checks++;
}

const string id = "5101", address = "newgen_5101", description = "fixture";
Equal("numeric cache key", AppearanceValues.CanDecode(id, address, id, address, true, description), true);
Equal("resource cache key", AppearanceValues.CanDecode(id, address, address, id, true, description), true);
foreach (var wrong in new[] { "51010", "005101", "newgen_51010", "newgen_x5101", "person_5101", null })
{
    Equal("wrong header resource", AppearanceValues.CanDecode(id, wrong, id, id, true, description), false);
    Equal("wrong cache key", AppearanceValues.CanDecode(id, address, wrong, id, true, description), false);
    Equal("wrong requested ID", AppearanceValues.CanDecode(id, address, id, wrong, true, description), false);
}
Equal("noncanonical ID", AppearanceValues.CurrentResource("005101", "newgen_005101"), false);
Equal("texture still loading or different", AppearanceValues.CanDecode(id, address, id, id, false, description), false);
Equal("empty appearance", AppearanceValues.CanDecode(id, address, id, id, true, " "), false);
Equal("eye shade", AppearanceValues.EyeColour("LightBlue"), "浅蓝色");
Equal("skin detail", AppearanceValues.SkinDetails("Freckles"), "面部雀斑");
Equal("no positive skin detail", AppearanceValues.SkinDetails("None"), null);
Equal("hair length", AppearanceValues.HairLength("Bald"), "光头");
Equal("facial hair", AppearanceValues.FacialHair("Stubble"), "短胡茬");
Equal("no facial hair", AppearanceValues.FacialHair("None"), "无胡须");
string[] colours = { "黑色", "金色", "棕色", "灰色", "浅金色", "浅棕色", "红色", "赤褐色", "白色" };
for (int index = 0; index < colours.Length; index++)
{
    Equal("natural hair palette column", AppearanceValues.HairColour(index, "Short"), colours[index]);
    Equal("natural facial hair palette column", AppearanceValues.FacialHairColour(index, "Stubble"), colours[index]);
}
foreach (string length in new[] { "Medium", "Long" })
{
    Equal("visible hair", AppearanceValues.HairColour(4, length), "浅金色");
    Equal("visible beard", AppearanceValues.FacialHairColour(7, length), "赤褐色");
}
foreach (int unknown in new[] { int.MinValue, -1, 9, 126, 127, 254, 256, 264, int.MaxValue })
{
    Equal("unnamed hair colour", AppearanceValues.HairColour(unknown, "Long"), null);
    Equal("unnamed facial hair colour", AppearanceValues.FacialHairColour(unknown, "Long"), null);
}
foreach (string length in new[] { "Bald", "None", "Stubble", "9", "FutureLength" })
    Equal("absent or unconfirmed head hair", AppearanceValues.HairColour(2, length), null);
foreach (string style in new[] { "None", "Short", "Bald", "9", "FutureStyle" })
    Equal("absent or unconfirmed facial hair", AppearanceValues.FacialHairColour(2, style), null);
Equal("skin palette", AppearanceValues.SkinColour("African8"), "深棕色肤色");
foreach (var unknown in new[] { "99", "Count", "FutureValue" })
{
    Equal("unknown eye colour", AppearanceValues.EyeColour(unknown), null);
    Equal("unknown skin detail", AppearanceValues.SkinDetails(unknown), null);
    Equal("unknown facial hair", AppearanceValues.FacialHair(unknown), null);
    Equal("unknown shade", AppearanceValues.SkinColour(unknown), null);
    Equal("unknown hair length", AppearanceValues.HairLength(unknown), null);
}
Equal<int?>("metres to cm", AppearanceValues.HeightCm(1.68f), 168);
foreach (var invalid in new[] { float.NaN, float.PositiveInfinity, 0f, -1f, 3f })
    Equal<int?>("invalid height", AppearanceValues.HeightCm(invalid), null);
Equal<int?>("weight", AppearanceValues.WeightKg(68), 68);
foreach (int invalid in new[] { -1, 0, 351 }) Equal<int?>("invalid weight", AppearanceValues.WeightKg(invalid), null);
// Four distinct corners and alpha values, starting from Unity's bottom row.
byte[] png = PortraitPng.Encode(new byte[] { 1,2,3,0, 4,5,6,64, 7,8,9,128, 10,11,12,255 }, 2, 2);
int idatLength = BinaryPrimitives.ReadInt32BigEndian(png.AsSpan(33));
using var encoded = new MemoryStream(png, 41, idatLength);
using var zlib = new ZLibStream(encoded, CompressionMode.Decompress);
using var rows = new MemoryStream();
zlib.CopyTo(rows);
Equal("PNG row order and RGBA", Convert.ToHexString(rows.ToArray()), "00070809800A0B0CFF000102030004050640");
Console.WriteLine($"{checks} appearance, identity and portrait image checks passed.");
