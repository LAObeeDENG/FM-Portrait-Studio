using System.Collections.Generic;

namespace Mymod.FM27;

// "PlayingTeam" can be the parent club. Direction describes the other row.
internal sealed record TeamContext(string? Playing, string? Other, string? Direction)
{
    internal string? Club => Direction switch { "to" => Other, "unknown" => null, _ => Playing };

    internal static TeamContext Read(IEnumerable<string> playing, IEnumerable<string> other)
    {
        string? direction = null;
        string? Row(IEnumerable<string> labels, bool first)
        {
            string? team = null;
            foreach (var text in labels)
            {
                string? hint = text.TrimEnd(':', '：').Trim().ToLowerInvariant() switch
                {
                    "母队" or "母隊" or "租借自" or "parent club" or "on loan from" or "loan from" => first ? "to" : "from",
                    "租借至" or "租借到" or "外租至" or "on loan to" or "loan to" or "on loan at" => "to",
                    _ => null
                };
                if (hint != null) direction = direction == null || direction == hint ? hint : "unknown";
                else if (text is not ("-" or "–" or "—")) team ??= text;
            }
            return team;
        }
        var primary = Row(playing, true);
        var secondary = Row(other, false);
        if (direction == "from" && (secondary == null || secondary == primary)) direction = "unknown";
        if (direction == "to" && secondary == primary) secondary = null;
        if (secondary != null && secondary != primary) direction ??= "unknown";
        return new(primary, secondary, direction);
    }

    internal TeamContext Resolve(bool? validLoan, bool? away, string? current, string? destination)
    {
        if (validLoan == true && away == true)
        {
            if (destination == null) return Direction is "to" or "from" ? this : new(Playing, null, "to");
            if (Direction is "to" or "from" && Club != null && Club != destination)
                return new(null, null, "unknown");
            return destination == Playing ? new(Playing, Other, "current") : new(Playing, destination, "to");
        }
        if (validLoan == false && away == false && current != null && current == Playing && Direction == null)
            return new(Playing, null, "current");
        return this;
    }

    internal void Apply(Dictionary<string, object?> profile, string evidence)
    {
        profile["club"] = Club;
        if (Direction != null)
        {
            var context = new Dictionary<string, string> { ["direction"] = Direction };
            if (Playing != null) context["playing_team"] = Playing;
            if (Other != null) context["other_team"] = Other;
            profile["team_context"] = context;
        }
        if (profile.GetValueOrDefault("provenance") is Dictionary<string, object?> provenance &&
            provenance.GetValueOrDefault("fields") is Dictionary<string, object?> fields)
        {
            if (Club == null) fields.Remove("club");
            else fields["club"] = new { source = "game_read", evidence = evidence + ": " + Club };
        }
    }
}
