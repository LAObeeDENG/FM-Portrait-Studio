using System;
using System.Collections.Generic;
using System.Reflection;
using FM.Graphics.CharacterBuilder.AssetRegistry;
using FM.Graphics.Portraits;
using FM.UI;
using HarmonyLib;
using UnityEngine;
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
    private static Func<Il2CppSystem.Object, NewGenPortraitCacheEntry?> _entry = null!;

    // Bind once. A delegate target is an IL2CPP wrapper; a managed cast alone is insufficient.
    private static Func<Il2CppSystem.Object, NewGenPortraitCacheEntry?> BindEntry<T>() where T : Il2CppSystem.Object
    {
        var get = typeof(T).GetProperty("entry")!.GetMethod!.CreateDelegate<Func<T, NewGenPortraitCacheEntry>>();
        return target => (target as T ?? target.TryCast<T>()) is { } typed ? get(typed) : null;
    }

    internal static void Install()
    {
        var harmony = new Harmony("local.mymod.fm27.hairmodel");
        try
        {
            var callbacks = typeof(NewGenPortraitManager).GetNestedTypes(BindingFlags.Public | BindingFlags.NonPublic);
            var method = PortraitCallback.Find(callbacks, typeof(NewGenPortraitCacheEntry), typeof(Texture2D))
                ?? throw new MissingMethodException("No unique FM portrait completion callback.");
            var bind = typeof(HairModelReader).GetMethod(nameof(BindEntry), BindingFlags.NonPublic | BindingFlags.Static)!;
            _entry = (Func<Il2CppSystem.Object, NewGenPortraitCacheEntry?>)bind.MakeGenericMethod(method.DeclaringType!).Invoke(null, null)!;
            harmony.Patch(method, prefix: new HarmonyMethod(typeof(HairModelReader), nameof(Completed)));
            harmony.PatchAll(typeof(Dressed));
            Plugin.Instance?.Log.LogInfo("Portrait model callback: " + method.DeclaringType!.Name);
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
                var callback = request.OnComplete?.Target;
                if (callback == null) return;
                var id = _entry(callback)?.RequestedID;
                if (string.IsNullOrEmpty(id)) return;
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
                    AppearanceValues.MaleRegistry(registry.name) ? ReadModel(beard, beardIndex) : null;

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

    private static void Completed(Il2CppSystem.Object __instance, Texture2D __0)
    {
        try
        {
            var id = _entry(__instance)?.RequestedID;
            if (__0 != null && id != null && Recent.TryGetValue(id, out var observed) &&
                observed.Callback.Target?.Pointer == __instance.Pointer)
                Recent[id] = observed with { Texture = new NativeWeakReference(__0) };
        }
        catch (Exception error) { Warn(error); }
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
