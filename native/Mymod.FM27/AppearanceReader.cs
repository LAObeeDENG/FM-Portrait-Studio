using System;
using System.Collections.Generic;
using System.Globalization;
using FM.UI;
using UnityEngine;

namespace Mymod.FM27;

internal static class AppearanceReader
{
    internal static void Read(SI.UI.Image image, string id, Dictionary<string, object?> appearance,
        Dictionary<string, object?> sources)
    {
        try
        {
            var portrait = OriginalPortrait.Match(image, id);
            if (portrait == null)
            {
                Log(id, "current resource, requested ID or displayed texture does not match the cache");
                return;
            }
            var (address, key, entry, visible) = portrait;
            var requestedId = entry.RequestedID;
            var description = entry.NewgenAppearanceDescription;
            if (!NewGenPortraitManager.TryDecodeAppearance(description, out var look))
            {
                Log(id, "FM could not decode the portrait's own description");
                return;
            }

            string binding = $"original portrait cache snapshot; ReportHeader ID={id}; PersonImage={address}; GetIDFromResourceID={key}; " +
                $"cache.RequestedID={requestedId}; same displayed texture; TryDecodeAppearance";
            var pending = new Dictionary<string, (object? Value, string Evidence)>();
            void Add(string name, object? value, string raw)
            {
                if (value == null)
                {
                    Log(id, "omitted " + raw);
                    return;
                }
                if (!appearance.ContainsKey(name)) pending.Add(name, (value, binding + "; NewgenAppearance." + raw));
            }
            void AddEnum<T>(string name, string field, T value, Func<string, string?> text, string interpretation = "")
                where T : struct, Enum
            {
                string label = value.ToString();
                Add(name, text(label), $"{field}: {typeof(T).FullName}.{label} ({Convert.ToInt32(value, CultureInfo.InvariantCulture)})" + interpretation);
            }

            AddEnum("eye_colour", "EyeColour", look.EyeColour, AppearanceValues.EyeColour);
            AddEnum("skin_details", "FaceDetail", look.FaceDetail, AppearanceValues.SkinDetails);
            AddEnum("facial_hair", "FacialHairStyle", look.FacialHairStyle, AppearanceValues.FacialHair);
            var (head, beard) = HairModelReader.ForPortrait(requestedId, visible!);
            AddEnum("hair_length", "HairLength", look.HairLength, AppearanceValues.HairLength, head?.Evidence("HairIndex") ?? "");
            void AddStyle(string field, HairModelReader.Model? model, string indexField)
            {
                if (model == null || appearance.ContainsKey(field)) return;
                string evidence = model.Evidence(indexField);
                Log(id, evidence.TrimStart(';', ' '));
                // The backend interprets a bound asset using its reviewed name and GUID.
                appearance[field] = null;
                sources["appearance." + field] = new {
                    source = "derived", resource_id = address, model = model.Name, guid = model.AssetGuid,
                    registry = model.Registry, version = model.Version, index = model.Index,
                    evidence = $"PersonImage={address}; cache.RequestedID={requestedId}{evidence}"
                };
            }
            AddStyle("hair_style", head, "HairIndex");
            AddStyle("facial_hair_style", beard, "FacialHairIndex");
            const string palette = "FM27 27.1.1 HairLit natural palette CLZ_HAIR_NATURAL_LUT, slice 0";
            Add("hair_colour", AppearanceValues.HairColour(look.HairColour, look.HairLength.ToString()),
                $"HairColour: Int32 {look.HairColour}; HairLength={look.HairLength}; {palette}");
            Add("facial_hair_colour", AppearanceValues.FacialHairColour(look.FacialHairColour, look.FacialHairStyle.ToString()),
                $"FacialHairColour: Int32 {look.FacialHairColour}; FacialHairStyle={look.FacialHairStyle}; {palette}");
            AddEnum("skin_colour", "SkinTone", look.SkinTone, AppearanceValues.SkinColour,
                "; approximate shade from RegenerateFM.Prompts.SkinToneWords");
            Add("height_cm", AppearanceValues.HeightCm(look.HeightMetres),
                "HeightMetres: Single " + look.HeightMetres.ToString("R", CultureInfo.InvariantCulture));
            Add("weight_kg", AppearanceValues.WeightKg(look.WeightKilos), $"WeightKilos: Int32 {look.WeightKilos}");
            foreach (var pair in pending)
            {
                appearance[pair.Key] = pair.Value.Value;
                sources["appearance." + pair.Key] = new {
                    source = "game_read", evidence = pair.Value.Evidence
                };
            }
        }
        catch (Exception error)
        {
            Log(id, $"appearance unavailable ({error.GetType().Name})");
        }
    }

    private static void Log(string id, string message) =>
        Plugin.Instance?.Log.LogInfo($"Appearance [{id}]: {message}");
}
