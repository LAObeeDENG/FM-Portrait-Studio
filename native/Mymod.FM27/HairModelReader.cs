using System;
using System.Collections.Generic;
using FM.Graphics.CharacterBuilder.AssetRegistry;
using FM.Graphics.Portraits;
using HarmonyLib;
using UnityEngine;
using CacheCallback = FM.UI.NewGenPortraitManager.__c__DisplayClass40_0;
using NativeWeakReference = Il2CppSystem.WeakReference;

namespace Mymod.FM27;

internal static class HairModelReader
{
    internal sealed record Model(string Registry, string Version, int Index, string Name, string AssetGuid)
    {
        internal string Evidence(string indexField) =>
            $"; OnDressed -> same portrait callback and displayed texture; registry={Registry}/{Version}; {indexField}={Index}; model={Name}; GUID={AssetGuid}";
    }

    // All three access points run on FM's Unity thread. Do not keep a rig,
    // callback, or rendered image alive after FM releases it.
    private sealed record Observation(Model? Head, Model? Beard, NativeWeakReference Callback, NativeWeakReference? Texture);
    private static readonly Dictionary<string, Observation> Recent = new();
    private static readonly Queue<string> Order = new();
    private static bool _warned;

    internal static void Install()
    {
        var harmony = new Harmony("local.mymod.fm27.hairmodel");
        try
        {
            harmony.PatchAll(typeof(Completed));
            harmony.PatchAll(typeof(Dressed));
        }
        catch (Exception error)
        {
            harmony.UnpatchSelf();
            Warn(error);
        }
    }

    [HarmonyPatch(typeof(NewgenPortraitRenderer), nameof(NewgenPortraitRenderer.OnDressed))]
    private static class Dressed
    {
        private static void Prefix(NewgenPortraitRenderer.Rig rig, NewgenPortraitRenderer.PortraitRequest request)
        {
            try
            {
                // This callback belongs to a specific cache entry. request.Id is
                // a renderer work number, and the seed need not be a player ID.
                var callback = request.OnComplete?.Target?.TryCast<CacheCallback>();
                var id = callback?.entry?.RequestedID;
                if (callback == null || string.IsNullOrEmpty(id)) return;
                var controller = rig.Controller;
                var look = request.Appearance;
                var registry = controller.CurrentDataSourceAssets?.GetHairRegistry(look.HairRegistryVersion);
                if (registry == null || controller.ManagerHairRegistry != registry) return;
                var headTable = registry.HeadHairTable;
                int headIndex = controller.HairIndex;
                var head = headTable != null && headIndex >= 0 && headIndex < headTable.Count
                    ? headTable.GetOrDefault(headIndex) : null;
                var beardTable = registry.FacialHairTable;
                int beardIndex = controller.FacialHairIndex;
                var beard = beardTable != null && beardIndex >= 0 && beardIndex < beardTable.Count
                    ? beardTable.GetOrDefault(beardIndex) : null;
                string version = look.HairRegistryVersion.ToString();
                Model? ReadModel(HairItem? item, int index)
                {
                    if (item == null || string.IsNullOrEmpty(item.Name)) return null;
                    string? guid = item.AssetReference?.AssetGUID;
                    return Guid.TryParseExact(guid, "N", out _) ? new(registry.name, version, index, item.Name, guid!) : null;
                }
                var headModel = head != null && head.HairLength == look.HairLength ? ReadModel(head, headIndex) : null;
                var beardModel = beard != null && beard.Length == look.FacialHairStyle &&
                    registry.name == "PlayerPortraitRenderMale_HairRegistry" ? ReadModel(beard, beardIndex) : null;

                if (!Recent.ContainsKey(id))
                {
                    if (Order.Count == 128) Recent.Remove(Order.Dequeue());
                    Order.Enqueue(id);
                }
                Recent[id] = new Observation(headModel, beardModel, new NativeWeakReference(callback), null);
            }
            catch (Exception error) { Warn(error); }
        }
    }

    [HarmonyPatch(typeof(CacheCallback), nameof(CacheCallback._ForwardQueuedEntries_b__0))]
    private static class Completed
    {
        private static void Prefix(CacheCallback __instance, Texture2D portrait)
        {
            try
            {
                var id = __instance.entry?.RequestedID;
                if (portrait != null && id != null && Recent.TryGetValue(id, out var observed) &&
                    observed.Callback.Target?.Pointer == __instance.Pointer)
                    Recent[id] = observed with { Texture = new NativeWeakReference(portrait) };
            }
            catch (Exception error) { Warn(error); }
        }
    }

    internal static (Model? Head, Model? Beard) ForPortrait(string id, Texture visible)
    {
        try
        {
            if (Recent.TryGetValue(id, out var observed) &&
                observed.Texture?.Target?.TryCast<Texture>() == visible)
                return (observed.Head, observed.Beard);
        }
        catch (Exception error) { Warn(error); }
        return (null, null);
    }

    private static void Warn(Exception error)
    {
        if (_warned) return;
        _warned = true;
        Plugin.Instance?.Log.LogWarning("Portrait hair model unavailable: " + error.Message);
    }
}
