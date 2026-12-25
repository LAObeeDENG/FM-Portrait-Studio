// Current-profile UI reading adapted from RegenerateFM (Rob Macrae), 6a0a4f57.
// GPL-3.0-or-later. Chinese date parsing, field provenance and strict newgen pairing added here.
using System;
using System.Collections.Generic;
using System.Globalization;
using System.Linq;
using System.Net;
using System.Text.RegularExpressions;
using Il2CppInterop.Runtime;
using SI.Bindable;
using SI.UI;
using UnityEngine.UIElements;

namespace Mymod.FM27;

internal static class ProfileReader
{
    private static readonly Regex Tags = new("<[^>]*>|\u200b");
    private static readonly Regex Age = new(@"^(?:(?:年龄|年齡|Age)\s*[:：]?\s*)?([1-9]\d?)\s*(?:岁|歲|years? old|y/o)(?!\s*以下)", RegexOptions.IgnoreCase);
    private static readonly Regex Calendar = new(@"(?<!\d)(\d{4})[-/.年](\d{1,2})[-/.月](\d{1,2})(?:日)?(?!\d)");
    private static readonly Regex MetricHeight = new(@"^(\d{2,3})\s*(?:厘米|公分|cm)$", RegexOptions.IgnoreCase);
    private static readonly Regex MetricWeight = new(@"^(\d{2,3})\s*(?:公斤|千克|kg)$", RegexOptions.IgnoreCase);
    private static readonly Regex Score = new(@"^(?:[1-9]|1\d|20)(?:\s*[-–—−~～至]\s*(?:[1-9]|1\d|20))?$");

    internal static Dictionary<string, object?> Read(VisualElement root, PlayerPage page, string rawPlayerId,
        PortraitSelection<SI.UI.Image> portrait)
    {
        var header = page.Header;
        var image = portrait.Image;
        var facts = new Dictionary<string, object?>();
        var sources = new Dictionary<string, object?>();
        var appearance = new Dictionary<string, object?>();
        var football = new Dictionary<string, object?>();
        void Add(Dictionary<string, object?> output, string key, object value, string evidence, string prefix = "")
        {
            output[key] = value;
            sources[prefix + key] = new { source = "game_read", evidence };
        }

        var banner = Named(header, "MovedMaximumBanner") ?? Named(header, "report-player-banner-max") ?? header;
        // Some layouts move the age out of the banner, or leave it on the matching menu header.
        var labels = Texts(banner);
        if (banner.Pointer != header.Pointer) labels = labels.Concat(Texts(header));
        if (page.MenuHeader.Pointer != header.Pointer) labels = labels.Concat(Texts(page.MenuHeader));
        bool ReadAge(string text, string source)
        {
            var match = Age.Match(text);
            if (!match.Success) return false;
            string evidence = source + ": " + text;
            Add(facts, "age", int.Parse(match.Groups[1].Value, CultureInfo.InvariantCulture), evidence);
            if (IsoDate(text) is string dob) Add(facts, "date_of_birth", dob, evidence);
            return true;
        }
        foreach (var text in labels)
            if (ReadAge(text, "ReportHeader")) break;
        if (!facts.ContainsKey("age") && image != null && PlayerPage.PhotoAgeBox(image) is {} box)
        {
            // Grok binds Person.Age and Person.DateOfBirth to two separate labels.
            var parts = Texts(box).ToArray();
            if (parts.Length == 2 && Age.IsMatch(parts[1])) Array.Reverse(parts);
            ReadAge(string.Join(" ", parts), box.name);
        }
        // Only search the top bar, above the player's report. Other dates in the profile
        // describe contracts, birthdays or matches and are never used as the save date.
        foreach (var element in TopBar(root))
        {
            if (element.worldBound.yMin < 0 || element.worldBound.yMax > 60) continue;
            var value = Label(element);
            if (value == null || IsoDate(value) is not string date) continue;
            Add(facts, "save_date", date, "游戏顶栏日期: " + value);
            break;
        }

        var nation = Plugin.Elements(header).Where(e => e.name == "NationLink" && Visible(e))
            .SelectMany(Texts).OrderByDescending(s => s.Length).FirstOrDefault();
        if (nation != null) Add(facts, "nationality", nation, "ReportHeader.NationLink: " + nation);

        var attributes = Named(root, "PlayerAttributesBlock");
        foreach (string path in new[] { "person.PositionCombinedStringLong", "person.PositionCombinedString" })
        {
            var position = Bound(header, path) ?? Bound(attributes, path)
                ?? (page.MenuHeader.Pointer != header.Pointer ? Bound(page.MenuHeader, path) : null);
            if (position == null) continue;
            Add(football, "position", position, path + ": " + position, "football_profile.");
            break;
        }

        var texts = Texts(attributes).ToList();
        for (int i = 1; i < texts.Count; i++)
        {
            var previous = texts[i - 1];
            if (previous is "身高" or "Height" && MetricHeight.Match(texts[i]) is { Success: true } height)
                Add(appearance, "height_cm", int.Parse(height.Groups[1].Value), previous + ": " + texts[i], "appearance.");
            if (previous is "体重" or "體重" or "Weight" && MetricWeight.Match(texts[i]) is { Success: true } weight)
                Add(appearance, "weight_kg", int.Parse(weight.Groups[1].Value), previous + ": " + texts[i], "appearance.");
        }
        if (attributes != null)
        {
            var values = new Dictionary<string, object?>();
            // AttributesRow has separate clickable and non-clickable branches. Both and
            // AttributesRowSmall use this class and put the visible value in AttributeBadge.
            foreach (var row in Plugin.Elements(attributes).Where(e => e.ClassListContains("attributes-row-number") && Visible(e)))
            {
                string? name = null, score = null;
                foreach (var cell in Plugin.Elements(row).Where(Visible))
                {
                    if (cell.name == "badge-text") score = Label(cell);
                    else if (cell.name == "text" || cell.TryCast<SIText>() != null && name == null) name = Label(cell);
                }
                if (string.IsNullOrWhiteSpace(name) || name.Length > 55 || score == null || !Score.IsMatch(score)) continue;
                Add(values, name, int.TryParse(score, out int number) ? (object)number : score,
                    "PlayerAttributesBlock .attributes-row-number: " + name + " / badge-text=" + score, "football_profile.attributes.");
            }
            if (values.Count > 0) football["attributes"] = values;
        }

        if (!portrait.Conflict && page.PortraitTarget(rawPlayerId, portrait.MappingImage) is { } target)
        {
            Add(facts, "is_newgen", target.Newgen, target.Evidence);
            Add(facts, "portrait_target_id", target.Newgen ? "r-" + rawPlayerId : rawPlayerId, target.Evidence);
            facts["portrait_evidence"] = target.Evidence;
            if (target.Newgen && image != null)
                AppearanceReader.Read(image, rawPlayerId, appearance, sources);
        }
        if (appearance.Count > 0) facts["appearance"] = appearance;
        if (football.Count > 0) facts["football_profile"] = football;
        facts["provenance"] = new Dictionary<string, object?> { ["fields"] = sources };
        return facts;
    }

    private static string? IsoDate(string text)
    {
        var m = Calendar.Match(text);
        if (!m.Success) return null;
        string numeric = $"{m.Groups[1].Value}-{m.Groups[2].Value}-{m.Groups[3].Value}";
        return DateTime.TryParseExact(numeric, "yyyy-M-d", CultureInfo.InvariantCulture, DateTimeStyles.None, out var date)
            ? date.ToString("yyyy-MM-dd", CultureInfo.InvariantCulture) : null;
    }

    private static bool Visible(VisualElement e) => e.worldBound.width > 0 && e.worldBound.height > 0;
    internal static VisualElement? Named(VisualElement? root, string name)
    {
        if (root == null) return null;
        var first = root.Q<VisualElement>(name);
        if (first == null || Visible(first)) return first;
        // A skin can keep an inactive copy before the visible one.
        foreach (var match in root.Query<VisualElement>(name, (string?)null).ToList())
            if (Visible(match)) return match;
        return null;
    }
    private static string? Label(VisualElement e)
    {
        string? raw = e.TryCast<TextElement>()?.text;
        if (string.IsNullOrWhiteSpace(raw)) return null;
        string value = WebUtility.HtmlDecode(Tags.Replace(raw, "")).Trim();
        return value.Length > 0 ? value : null;
    }
    private static IEnumerable<string> Texts(VisualElement? root) => root == null
        ? Enumerable.Empty<string>() : Plugin.Elements(root).Where(e => e.visible && Visible(e)).Select(Label).OfType<string>();

    internal static TeamContext Teams(PlayerPage page)
    {
        IEnumerable<string> Row(string name) =>
            Texts(Named(page.Header, name)).Concat(page.Header.Pointer == page.MenuHeader.Pointer
                ? Enumerable.Empty<string>() : Texts(Named(page.MenuHeader, name)));
        return TeamContext.Read(Row("PlayingTeam"), Row("TeamAwayFromOrTo"));
    }

    private static string? Bound(VisualElement? root, string path)
    {
        if (root == null) return null;
        foreach (var element in Plugin.Elements(root).Where(Visible))
        {
            var text = element.TryCast<SIText>();
            if (text == null) continue;
            var binding = text.m_textBinding;
            if (binding.Kind == BindingMethodKind.Direct &&
                string.Equals(binding.Direct?.Path.ToString(), path, StringComparison.OrdinalIgnoreCase) &&
                Label(element) is string value) return value;
        }
        return null;
    }

    private static IEnumerable<VisualElement> TopBar(VisualElement element)
    {
        if (!Visible(element) || element.worldBound.y >= 60) yield break;
        yield return element;
        for (int i = 0; i < element.hierarchy.childCount; i++)
            foreach (var child in TopBar(element.hierarchy.ElementAt(i))) yield return child;
    }
}
