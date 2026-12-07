using System;
using FM.UI;
using UnityEngine;
using UnityEngine.UIElements;
using GameImage = SI.UI.Image;

namespace Mymod.FM27;

internal sealed record OriginalPortrait(string ResourceId, Texture Source, Texture2D Preview)
{
    internal sealed record Binding(string Address, string Key, NewGenPortraitCacheEntry Entry, Texture Visible);

    internal static Binding? Match(GameImage? image, string id)
    {
        var address = image?.m_imageAddressableID;
        if (image == null || !AppearanceValues.CurrentResource(id, address)) return null;
        var manager = NewGenPortraitManager.Instance;
        var key = manager?.GetIDFromResourceID(address);
        if (key == null || !AppearanceValues.MatchesId(id, key) || manager?.m_entries == null ||
            !manager.m_entries.TryGetValue(key, out var entry) || entry == null) return null;
        Texture? visible = image.sprite != null ? image.sprite.texture : image.image;
        return AppearanceValues.CanDecode(id, address, key, entry.RequestedID,
            visible != null && entry.PortraitTexture == visible, entry.NewgenAppearanceDescription)
            ? new Binding(address!, key, entry, visible!) : null;
    }

    // The caller supplies only the verified profile subtree, once per read.
    internal static PortraitSelection<GameImage> Find(VisualElement scope, string id)
    {
        var result = new PortraitSelection<GameImage>();
        string person = "person_" + id, newgen = "newgen_" + id;
        foreach (var element in Plugin.Elements(scope))
        {
            var image = element.TryCast<GameImage>();
            if (image == null) continue;
            var address = image.m_imageAddressableID;
            if (address == newgen) result.AddNewgen(Displayed(image) ? image : null);
            else if (address == person && Displayed(image)) result.AddStock(image);
        }
        return result;
    }

    internal static bool Displayed(VisualElement image)
    {
        var bounds = image.worldBound;
        var clip = image.worldClip;
        if (image.panel == null || !(bounds.width > 0 && bounds.height > 0) ||
            !(clip.width > 0 && clip.height > 0) || !bounds.Overlaps(clip)) return false;
        for (var node = image; node != null; node = node.parent)
        {
            var style = node.resolvedStyle;
            if (style.display == DisplayStyle.None || style.visibility != Visibility.Visible ||
                !(style.opacity > 0)) return false;
        }
        return true;
    }

    internal static OriginalPortrait? Capture(GameImage? image, string id)
    {
        var match = Match(image, id);
        if (match == null) return null;
        var source = match.Visible;
        var sprite = image!.sprite;
        if (sprite != null && sprite.packed && sprite.packingRotation != SpritePackingRotation.None) return null;
        var rect = sprite != null ? sprite.textureRect : new Rect(0, 0, source.width, source.height);
        int width = Mathf.RoundToInt(rect.width), height = Mathf.RoundToInt(rect.height);
        // A native portrait is small. An unexpected atlas-wide rectangle is not a headshot.
        if (width < 8 || height < 8 || width > 2048 || height > 2048) return null;
        var previous = RenderTexture.active;
        var temp = RenderTexture.GetTemporary(width, height, 0, RenderTextureFormat.ARGB32, RenderTextureReadWrite.sRGB);
        Texture2D? result = null;
        try
        {
            Graphics.Blit(source, temp, new Vector2(rect.width / source.width, rect.height / source.height),
                new Vector2(rect.x / source.width, rect.y / source.height));
            RenderTexture.active = temp;
            result = new Texture2D(width, height, TextureFormat.RGBA32, false);
            result.ReadPixels(new Rect(0, 0, width, height), 0, 0);
            result.Apply(false, false);
            return new OriginalPortrait(match.Address, source, result);
        }
        catch
        {
            if (result != null) UnityEngine.Object.Destroy(result);
            throw;
        }
        finally
        {
            RenderTexture.active = previous;
            RenderTexture.ReleaseTemporary(temp);
        }
    }

    internal byte[] Png(GameImage? image, string id)
    {
        var now = Match(image, id);
        if (now == null || now.Address != ResourceId || now.Visible != Source)
            throw new InvalidOperationException("当前原始3D头像已变化，请重新打开面板。");
        // The reconstructed Unity PNG encoder fails in FM's IL2CPP interop.
        // GetPixels32 has an actual game method and returns Unity's bottom-up rows.
        var pixels = Preview.GetPixels32(0);
        int width = Preview.width, height = Preview.height;
        if (pixels == null || pixels.Length != width * height)
            throw new InvalidOperationException("原始3D头像像素未准备好。");
        var rgba = new byte[pixels.Length * 4];
        for (int i = 0; i < pixels.Length; i++)
        {
            var pixel = pixels[i];
            int dest = i * 4;
            rgba[dest] = pixel.r;
            rgba[dest + 1] = pixel.g;
            rgba[dest + 2] = pixel.b;
            rgba[dest + 3] = pixel.a;
        }
        return PortraitPng.Encode(rgba, width, height);
    }
}
