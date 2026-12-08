using System;
using System.Collections.Generic;
using SI.Bindable;
using SI.Core;

namespace Mymod.FM27;

// FM's PlayerReportHeaderMaxTeamSection distinguishes loans from trials with
// these two flags. Never infer the loan club from the portrait or shirt image.
internal sealed class PlayerTeamReader : IDisposable
{
    private const string LoanTeam = "LoanClub.MainTeam";
    private readonly PlayerPage _page;
    private readonly Dictionary<string, object?> _profile;
    private readonly TeamContext _rows;
    private readonly long _until = Environment.TickCount64 + 1500;
    private readonly Bindings.Key[] _keys = new Bindings.Key[3];
    private readonly Bindings.ValueChangedCallback[] _callbacks = new Bindings.ValueChangedCallback[3];
    private bool? _valid, _away;
    private string? _teamPath, _teamName;
    private bool _nameRead, _resolved;
    private GameKitReader? _kit;

    private PlayerTeamReader(PlayerPage page, Dictionary<string, object?> profile)
    {
        _page = page;
        _profile = profile;
        _rows = ProfileReader.Teams(page);
        _rows.Apply(profile, _rows.Direction == "to" ? "ReportHeader.TeamAwayFromOrTo" : "ReportHeader.PlayingTeam");
    }

    internal static PlayerTeamReader? Begin(PlayerPage page, string id, Dictionary<string, object?> profile)
    {
        PlayerTeamReader? reader = null;
        try
        {
            reader = new(page, profile);
            if (page.Identity.Id == id && page.BoundPerson(id) is {} person &&
                GameSubsystems.TryGet<Bindings>(out var bindings) && bindings != null)
            {
                reader.Bind(bindings, person, 0, "LoanContract.IsValid", value => reader._valid = Flag(value));
                reader.Bind(bindings, person, 1, "IsAwayFromContractClub", value => reader._away = Flag(value));
            }
        }
        catch (Exception error) { Plugin.Instance?.Log.LogDebug("Loan flags unavailable: " + error.Message); }
        return reader;
    }

    private static bool? Flag(string? value) => bool.TryParse(value, out var flag) ? flag : null;

    private void Bind(Bindings bindings, TypedValue person, int slot, string path, Action<string?> receive)
    {
        _callbacks[slot] = new Action<Bindings.Key, TypedValue>((_, value) =>
            receive(value == null || value.IsNull ? null : value.AsString()));
        _keys[slot] = BindingUtils.Request(bindings, person, path, _page.IdControl!, _callbacks[slot]);
    }

    internal bool Ready()
    {
        if (_resolved) return KitReady();
        bool expired = Environment.TickCount64 >= _until;
        if (!expired && ((_valid == null && _keys[0].IsValid()) || (_away == null && _keys[1].IsValid()))) return false;
        if (!expired && _teamPath == null && _valid.HasValue && _valid == _away)
        {
            _teamPath = _valid == true ? LoanTeam : "Team";
            try
            {
                if (_page.Identity.Id is string id && _page.BoundPerson(id) is {} person &&
                    GameSubsystems.TryGet<Bindings>(out var bindings) && bindings != null)
                    Bind(bindings, person, 2, _teamPath + ".Name", value =>
                    {
                        _teamName = GameKitReader.VisibleName(value);
                        _nameRead = true;
                    });
            }
            catch (Exception error) { Plugin.Instance?.Log.LogDebug("Team name unavailable: " + error.Message); }
        }
        if (!expired && !_nameRead && _keys[2].IsValid()) return false;

        _resolved = true;
        bool loan = _teamPath == LoanTeam;
        var team = _rows.Resolve(_valid, _away, loan ? null : _teamName, loan ? _teamName : null);
        if (team != _rows)
            team.Apply(_profile, $"Person.LoanContract.IsValid={_valid}, IsAwayFromContractClub={_away}, {_teamPath}.Name");
        // A loan always uses the same LoanClub.MainTeam that supplied the name.
        // Normal pages without verified Person bindings retain the mapped row.
        if (team.Club != null)
        {
            if (loan && team.Club == _teamName)
                _kit = GameKitReader.Begin(_page, _profile, LoanTeam);
            else if (team.Direction != "to")
            {
                _kit = GameKitReader.Begin(_page, _profile, null);
                if (_kit == null && _teamPath == "Team" && team.Club == _teamName)
                    _kit = GameKitReader.Begin(_page, _profile, "Team");
            }
        }
        return KitReady();
    }

    private bool KitReady()
    {
        if (_kit == null) return true;
        if (!_kit.Ready()) return false;
        _kit.Dispose();
        _kit = null;
        return true;
    }

    public void Dispose()
    {
        _kit?.Dispose();
        for (int i = 0; i < _keys.Length; i++)
            if (_keys[i].IsValid())
                try { BindingUtils.UnbindIfValid(ref _keys[i], _callbacks[i]); }
                catch (Exception error) { Plugin.Instance?.Log.LogDebug("Team binding unavailable: " + error.Message); }
    }
}
