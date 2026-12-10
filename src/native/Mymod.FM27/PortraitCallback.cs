using System;
using System.Reflection;

namespace Mymod.FM27;

internal static class PortraitCallback
{
    // FM renumbers compiler-generated closures between builds. Only patch a unique match.
    internal static MethodInfo? Find(Type[] nested, Type entry, Type texture)
    {
        MethodInfo? match = null;
        const BindingFlags flags = BindingFlags.Instance | BindingFlags.Public | BindingFlags.DeclaredOnly;
        foreach (var type in nested)
        {
            var property = type.GetProperty("entry", flags);
            if (property?.PropertyType != entry || property.GetMethod == null) continue;
            var method = type.GetMethod("_ForwardQueuedEntries_b__0", flags, null, new[] { texture }, null);
            if (method == null || method.ReturnType != typeof(void)) continue;
            if (match != null) return null;
            match = method;
        }
        return match;
    }
}
