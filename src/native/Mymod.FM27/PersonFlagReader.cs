using System;
using System.Collections.Generic;
using SI.Bindable;
using SI.Core;

namespace Mymod.FM27;

// Some skins render the portrait outside PersonPicture. Ask the same Person
// that supplied the header ID, never a nearby squad row or a guessed ID range.
internal sealed class PersonFlagReader : IDisposable
{
    private Bindings.Key _key;
    private readonly Bindings.ValueChangedCallback _callback;
    private readonly long _until = Environment.TickCount64 + 1500;
    private bool? _regenerated;

    private PersonFlagReader()
    {
        _callback = new Action<Bindings.Key, TypedValue>((_, value) =>
        {
            if (value != null && !value.IsNull && bool.TryParse(value.AsString(), out var flag))
                _regenerated = flag;
        });
    }

    internal static PersonFlagReader? Begin(PlayerPage page, string id)
    {
        try
        {
            if (page.Identity.Id != id || page.BoundPerson(id) is not {} person ||
                !GameSubsystems.TryGet<Bindings>(out var bindings) || bindings == null) return null;
            var reader = new PersonFlagReader();
            reader._key = BindingUtils.Request(bindings, person, "Regenerated", page.IdControl!, reader._callback);
            return reader._key.IsValid() ? reader : null;
        }
        catch (Exception error)
        {
            Plugin.Instance?.Log.LogDebug("Person.Regenerated unavailable: " + error.Message);
            return null;
        }
    }

    internal bool Ready => _regenerated.HasValue || Environment.TickCount64 >= _until;

    internal void Apply(string id, Dictionary<string, object?> profile)
    {
        // A generated person still needs a matching newgen resource.
        if (_regenerated != false) return;
        profile["is_newgen"] = false;
        profile["portrait_target_id"] = id;
        profile["portrait_evidence"] = $"Person.UniqueId={id};Person.Regenerated=false";
    }

    public void Dispose()
    {
        try { BindingUtils.UnbindIfValid(ref _key, _callback); }
        catch (Exception error) { Plugin.Instance?.Log.LogDebug("Person binding unavailable: " + error.Message); }
    }
}
