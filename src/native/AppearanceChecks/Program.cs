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
if (OperatingSystem.IsWindows())
{
    Equal("custom graphics folder", PortraitPaths.Pack(@"D:\我的 FM\graphics"), @"D:\我的 FM\graphics\MymodPortraits");
    Equal("alternate separators", PortraitPaths.Pack("E:/FM/Graphics/"), @"E:\FM\Graphics\MymodPortraits");
    foreach (string? path in new[] { null, "", "graphics", @"\FM\graphics", @"C:FM\graphics", @"C:\FM\games",
        @"D:\FM\..\graphics", @"\\server\share\graphics", @"\\?\C:\FM\graphics", @"C:\FM:extra\graphics" })
    {
        try { PortraitPaths.Pack(path); }
        catch (InvalidDataException) { checks++; continue; }
        throw new InvalidOperationException($"Invalid graphics path accepted: {path}");
    }
}
var oldCallback = typeof(Callbacks.__c__DisplayClass40_0);
var newCallback = typeof(Callbacks.__c__DisplayClass43_0);
foreach (var target in new[] { oldCallback, newCallback })
{
    var callback = PortraitCallback.Find(new[] { typeof(Callbacks.WrongEntry), target }, typeof(string), typeof(byte[]));
    Equal("portrait callback follows signature", callback?.DeclaringType, target);
}
Equal("wrong texture", PortraitCallback.Find(new[] { newCallback }, typeof(string), typeof(int)), null);
Equal("ambiguous callbacks", PortraitCallback.Find(new[] { oldCallback, newCallback }, typeof(string), typeof(byte[])), null);
Equal("original beard registry", AppearanceValues.MaleRegistry("PlayerPortraitRenderMale_HairRegistry"), true);
Equal("updated beard registry", AppearanceValues.MaleRegistry("PlayerPortraitRenderMale_HairRegistry_Update2"), true);
Equal("unreviewed registry", AppearanceValues.MaleRegistry("PlayerPortraitRenderMale_HairRegistry_Update3"), false);
var ordinary = TeamContext.Read(new[] { "甲" }, Array.Empty<string>());
Equal("unqualified name", ordinary.Club, "甲");
Equal("unqualified is not confirmed", ordinary.Direction, null);
Equal("live current team", ordinary.Resolve(false, false, "甲", null).Direction, "current");
Equal("different person team is inconclusive", ordinary.Resolve(false, false, "乙", null).Direction, null);
var away = TeamContext.Read(new[] { "甲" }, new[] { "租借至", "乙" });
Equal("outgoing loan", away.Club, "乙");
Equal("ambiguous second team", TeamContext.Read(new[] { "甲" }, new[] { "乙" }).Club, null);
Equal("missing destination", TeamContext.Read(new[] { "甲" }, new[] { "租借至" }).Club, null);
Equal("incoming loan", TeamContext.Read(new[] { "甲" }, new[] { "On Loan From", "乙" }).Club, "甲");
Equal("unpaired parent label", TeamContext.Read(new[] { "甲" }, new[] { "母队" }).Club, null);
Equal("parent repeated in both rows", TeamContext.Read(new[] { "甲" }, new[] { "母队", "甲" }).Club, null);
Equal("unknown direction resolved via loan club", TeamContext.Read(new[] { "甲" }, new[] { "母队" }).Resolve(true, true, null, "乙").Club, "乙");
Equal("trial alone cannot imply a loan", ordinary.Resolve(false, true, "甲", "乙").Direction, null);
Equal("loan already displayed", ordinary.Resolve(true, true, null, "甲").Direction, "current");
Equal("parent label in playing row", TeamContext.Read(new[] { "母队", "甲" }, Array.Empty<string>()).Club, null);
Equal("active loan beats parent", ordinary.Resolve(true, true, "甲", "乙").Club, "乙");
Equal("missing active destination", ordinary.Resolve(true, true, "甲", null).Club, null);
Equal("conflicting loan destination", away.Resolve(true, true, "甲", "丙").Club, null);
Equal("conflict cannot use old parent as evidence", away.Resolve(true, true, "甲", "丙").Playing, null);
Equal("inactive loan cannot override", ordinary.Resolve(false, false, "甲", "乙").Club, "甲");
Equal("bound database ID", PlayerId.Parse("28127875"), "28127875");
Equal("numeric ID normalization", PlayerId.Parse("005101"), "5101");
Equal("prefixed player ID", PlayerId.Parse("r-28127875"), "28127875");
Equal("formatted profile ID", PlayerId.FromLabel("ID：r-28127875"), "28127875");
Equal("numeric profile ID", PlayerId.FromLabel("ID: 5101"), "5101");
Equal("actual newgen resource", PlayerId.FromNewgen("newgen_28127875"), "28127875");
foreach (var invalid in new[] { null, "0", "r-", "r-0", "r-001", "-1", "5101abc", "12345678901234567890" })
    Equal("reject malformed profile ID", PlayerId.Parse(invalid), null);
foreach (var invalid in new[] { "UID: 5101", "ID: 51,000", "ID: 5101abc", "ID: 5101-9" })
    Equal("no partial label ID", PlayerId.FromLabel(invalid), null);
foreach (var invalid in new[] { "person_5101", "newgen_r-5101", "newgen_5101x", "newgen_05101", "newgen_0", null })
    Equal("reject unrelated portrait", PlayerId.FromNewgen(invalid), null);
var images = new PortraitSelection<string>();
images.AddStock("photo");
Equal("visible stock photo", images.Image, "photo");
Equal("visible stock contradicts stale newgen target", images.ConflictsWith(true), true);
Equal("matching stock target", images.ConflictsWith(false), false);
Equal("stock photo has no conflict", images.Conflict, false);
images.AddNewgen(null);
Equal("hidden newgen blocks numeric photo and silhouette", images.Conflict, true);
Equal("hidden newgen has no usable image", images.Image, null);
Equal("do not search past contradictory controls", images.NeedsLookup, false);
Equal("hidden newgen vetoes numeric target", images.ConflictsWith(false), true);
images.AddNewgen("visible");
images.AddNewgen(null);
images.AddStock("photo");
Equal("unique visible newgen takes priority", images.Image, "visible");
Equal("unique visible newgen resolved", images.Conflict, false);
Equal("one visible newgen still wins over stock", images.ConflictsWith(true), false);
images.AddNewgen("duplicate");
images.AddStock("photo");
Equal("two visible newgens block silhouette", images.Conflict, true);
Equal("no duplicate image used for reference", images.Image, null);
Equal("mixed duplicate cannot supply mapping", images.MappingImage, null);
var copies = new PortraitSelection<string>();
Equal("no controls do not invalidate a verified mapping", copies.ConflictsWith(true), false);
copies.AddNewgen(null);
Equal("hidden-only layout may have another visible header", copies.NeedsLookup, true);
copies.AddNewgen("large");
copies.AddNewgen("small");
Equal("duplicates need no more searching", copies.NeedsLookup, false);
Equal("same visible resource confirms mapping", copies.MappingImage, "large");
Equal("no arbitrary texture for multiple controls", copies.Image, null);
Equal("same resource is not a conflict", copies.Conflict, false);
Equal("copies allow newgen target", copies.ConflictsWith(true), false);
Equal("copies veto stale numeric target", copies.ConflictsWith(false), true);
copies.AddStock("photo");
Equal("mixed duplicate stays blocked in reverse order", copies.Conflict, true);
Equal("mixed duplicate cannot fall back to stock", copies.MappingImage, null);
Equal("mixed duplicate vetoes stale newgen target", copies.ConflictsWith(true), true);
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

static class Callbacks
{
    public class __c__DisplayClass40_0
    {
        public string entry => "old";
        public void _ForwardQueuedEntries_b__0(byte[] portrait) { }
    }
    public class __c__DisplayClass43_0
    {
        public string entry => "new";
        public void _ForwardQueuedEntries_b__0(byte[] portrait) { }
    }
    public class WrongEntry
    {
        public int entry => 0;
        public void _ForwardQueuedEntries_b__0(byte[] portrait) { }
    }
}
