using System;
using System.Collections.Generic;
using System.Text.RegularExpressions;
using Il2CppInterop.Runtime;
using SI.Bindable;
using SI.Core;
using UnityEngine;
using UnityEngine.UIElements;

namespace Mymod.FM27;

// FM's IGEKitDetailsTile uses distinct outfield and keeper kits off the same Team.
internal sealed class GameKitReader : IDisposable
{
    private static readonly Regex KeeperPosition = new(@"门将|門將|守门员|守門員|\b(?:gk|goalkeeper|keeper)\b", RegexOptions.IgnoreCase);
    private static readonly Regex OutfieldPosition = new(@"[后後中边邊翼][卫衛]|[后後前]腰|中[场場]|[前中边邊]鋒|[前中边邊]锋|清道夫|\b(?:defend\w*|back|midfield\w*|forward|winger|striker|sweeper(?!\s+keeper)|d[clr]?|wb[lr]?|[clr]b|dm|sw|am[clr]?|m[clr]?|cm|stc?|fc?|fw)\b", RegexOptions.IgnoreCase);
    private readonly string[] _paths;
    private readonly Bindings.Key[] _keys = new Bindings.Key[4];
    private readonly Bindings.ValueChangedCallback[] _callbacks = new Bindings.ValueChangedCallback[4];
    private readonly string?[] _values = new string?[4];
    private readonly string?[] _types = new string?[4];
    private readonly string _club;
    private readonly string _role;
    private string _source = "ReportHeader/PlayingTeam binding view team=teamtodisplay";
    private readonly Dictionary<string, object?> _profile;
    private readonly float _deadline = Time.unscaledTime + 1.5f;

    private GameKitReader(string club, string role, Dictionary<string, object?> profile)
    {
        _club = club;
        _role = role;
        string kit = role == "keeper" ? "KitHomeGK" : "KitHome";
        _paths = new[] { "Name", kit + ".BackgroundColour", kit + ".ForegroundColour", kit + ".outlinecolour" };
        _profile = profile;
        for (int i = 0; i < _paths.Length; i++)
        {
            int slot = i;
            _callbacks[i] = new Action<Bindings.Key, TypedValue>((_, value) =>
            {
                _types[slot] = value?.DataType?.FullName;
                _values[slot] = value == null || value.IsNull ? null : slot == 0 ? VisibleName(value.AsString()) : Colour(value);
            });
        }
    }

    internal static string? VisibleName(string? value)
    {
        // FM links encode SOH + interaction payload + STX + displayed name + SOH.
        if (value != null && value.StartsWith('\u0001') && value.EndsWith('\u0001'))
        {
            int start = value.IndexOf('\u0002');
            if (start >= 0) value = value[(start + 1)..^1];
        }
        // The visible profile label strips the same zero-width word separators.
        value = value?.Replace("\u200b", "").Trim();
        return value is null or "" or "-" or "–" or "—" ? null : value;
    }

    internal static GameKitReader? Begin(PlayerPage page, Dictionary<string, object?> profile, string? teamPath)
    {
        if (profile.GetValueOrDefault("football_profile") is not Dictionary<string, object?> football ||
            football.GetValueOrDefault("position") is not string position) return null;
        bool keeper = KeeperPosition.IsMatch(position);
        bool outfield = OutfieldPosition.IsMatch(position);
        if (keeper == outfield) return null;
        string role = keeper ? "keeper" : "outfield";
        if (profile.GetValueOrDefault("club") is not string club || string.IsNullOrWhiteSpace(club)) return null;
        GameKitReader? reader = null;
        try
        {
            if (!GameSubsystems.TryGet<Bindings>(out var bindings) || bindings == null) return null;
            if (teamPath != null)
            {
                if (page.Identity.Id is not string id || page.BoundPerson(id) is not {} person) return null;
                reader = new GameKitReader(club, role, profile) { _source = "Person." + teamPath };
                for (int i = 0; i < reader._paths.Length; i++)
                    reader._keys[i] = BindingUtils.Request(bindings, person, teamPath + "." + reader._paths[i],
                        page.IdControl!, reader._callbacks[i]);
                return reader;
            }
            var team = ProfileReader.Named(page.Header, "PlayingTeam");
            if (team == null) return null;
            // As with the current person ID, use the link remapper's live view key.
            // Element-level BindWithinScopeIfValid has no view on this FM27 layout.
            // The adjacent TeamIcon48px branch and PlayingTeam share this row.
            var row = team.parent?.parent;
            if (row == null) return null;
            foreach (var element in Plugin.Elements(row))
            {
                var remapper = element.TryCast<BindingRemapper>();
                if (remapper?.Mappings == null) continue;
                foreach (var mapping in remapper.Mappings)
                {
                    if (mapping.from != "team" || mapping.to != "teamtodisplay") continue;
                    var view = remapper.TryCast<IBindableComponent>()?.GetView();
                    if (view == null) continue;
                    var key = view.Key;
                    if (!bindings.TryGetNode(ref key, out var scope) || scope == null) continue;
                    for (var node = scope.FirstChild; node != null; node = node.NextSibling)
                    {
                        if (!string.Equals(node.Name, "team", StringComparison.OrdinalIgnoreCase)) continue;
                        var value = node.Value;
                        var alias = node.Alias;
                        if ((value == null || value.IsNull) && alias.IsValid() &&
                            bindings.TryGetNode(ref alias, out var target)) value = target?.Value;
                        if (value == null || value.IsNull) continue;
                        reader = new GameKitReader(club, role, profile);
                        // Request from the UI's already bound Team value, without resolving
                        // another string scope. Capture callbacks before transient nodes expire.
                        for (int i = 0; i < reader._paths.Length; i++)
                            reader._keys[i] = BindingUtils.Request(bindings, value, reader._paths[i], remapper, reader._callbacks[i]);
                        Plugin.Instance?.Log.LogInfo($"Home kit [{club}]: current team type={value.DataType?.FullName}");
                        return reader;
                    }
                    var names = new List<string>();
                    for (var node = scope.FirstChild; node != null; node = node.NextSibling)
                        names.Add(node.Name + ":" + node.Value?.DataType?.FullName);
                    Plugin.Instance?.Log.LogInfo($"Home kit [{club}]: no bound team value; children=" + string.Join(", ", names));
                }
            }
            Plugin.Instance?.Log.LogInfo($"Home kit [{club}]: current team link has no mapped binding view");
            return null;
        }
        catch (Exception error)
        {
            Plugin.Instance?.Log.LogInfo("Home kit binding unavailable: " + error.Message);
            reader?.Dispose();
            return null;
        }
    }

    // Polled on Unity's UI thread while this exact player panel is still open.
    // The HTTP context is sent once, after values arrive or the short wait ends.
    internal bool Ready()
    {
        bool expired = Time.unscaledTime >= _deadline;
        try
        {
            if (_values[0] != _club || _values[1] == null)
            {
                if (expired) LogValues();
                return expired;
            }
            var background = _values[1];
            var foreground = _values[2];
            var outline = _values[3];
            if (!expired && (foreground == null || outline == null)) return false;
            string description = (_role == "keeper" ? "主场门将球衣，主色 " : "主场外场球衣，主色 ") + background;
            if (foreground != null && foreground != background) description += "，辅色 " + foreground;
            if (outline != null && outline != background) description += "，描边色 " + outline;
            _profile["game_kit"] = new { club = _club, role = _role, description = description + "。" };
            Plugin.Instance?.Log.LogInfo($"Home kit [{_club}]: {description}");
            if (_profile.GetValueOrDefault("provenance") is Dictionary<string, object?> provenance &&
                provenance.GetValueOrDefault("fields") is Dictionary<string, object?> fields)
                fields["game_kit.description"] = new { source = "game_read",
                    evidence = $"{_source}; team.Name={_club}; {_paths[1]}={background}, {_paths[2]}={foreground}, {_paths[3]}={outline}" };
            return true;
        }
        catch (Exception error)
        {
            if (expired) Plugin.Instance?.Log.LogInfo("Home kit colours unavailable: " + error.Message);
            return expired;
        }
    }

    private void LogValues()
    {
        var details = new List<string>();
        for (int i = 0; i < _keys.Length; i++)
        {
            string path = "team." + _paths[i];
            details.Add($"{path}: key={_keys[i].IsValid()}, type={_types[i] ?? "null"}, value={_values[i] ?? "null"}");
        }
        Plugin.Instance?.Log.LogInfo($"Home kit [{_club}] unavailable: " + string.Join("; ", details));
    }

    private static string? Colour(TypedValue value)
    {
        if (!value.TryGet<Color32>(out var rgb))
        {
            if (!value.TryGet<Color>(out var colour)) return null;
            rgb = colour;
        }
        return rgb.a == 0 ? null : $"#{rgb.r:X2}{rgb.g:X2}{rgb.b:X2}";
    }

    public void Dispose()
    {
        for (int i = 0; i < _keys.Length; i++)
            if (_keys[i].IsValid())
                try { BindingUtils.UnbindIfValid(ref _keys[i], _callbacks[i]); }
                catch (Exception error) { Plugin.Instance?.Log.LogDebug("Kit binding already unavailable: " + error.Message); }
    }
}
