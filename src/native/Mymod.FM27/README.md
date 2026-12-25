# FM27 native portrait panel

The plugin targets .NET 6. The tested host is BepInEx be.760 on Windows Steam FM27 27.1.1, 27.2.0 and 27.2.1. Before building, prepare the SDK and generate the local game's BepInEx interop assemblies as described in the [development setup](../../../docs/development/README.md).

Choose `操作 → 生成头像` on the player's page to open the Unity UI Toolkit panel. The header button remains available until FM accepts the menu entry. `ProfileReader`, the verified original-portrait cache and the hair/beard registries supply player facts. Style and identity intent remain separate; a generated image is a candidate until the player explicitly adopts it. Restoring the game portrait removes only this project's mapping and retains candidates and the accepted identity reference.

The panel calls the local Python core through `NativeClient`. The plugin starts a hidden helper when needed, validates its game owner and project path, and the helper exits after its owning game. Normal mode has no development website; ModelScope/OpenAI adapters, JSON configuration, durable image jobs and manual import share the same candidate pipeline. Provider capabilities and live validation are documented in [PROVIDERS](../../../docs/PROVIDERS.md).

Career identity comes from actual load/save observations and verified lineage, not a player-selected save label. Each panel opening uses a new view ID; late work cannot attach to another player. Image writes and rollback are handled by Python; `GamePortraits` refreshes FM after adoption or restoration. See [CAREER_CONTEXT](../../../docs/development/CAREER_CONTEXT.md) and [CONTRACTS](../../../docs/development/CONTRACTS.md).

Original 3D capture uses `GetPixels32` and the managed `PortraitPng` encoder. Do not restore Unity's reconstructed `ImageConversion.EncodeToPNG` call: it caused an IL2CPP crash. Original-resource ID, requested ID and displayed texture must agree. Kit uploads and candidate imports remain distinct; file selection only opens after an explicit player action.

```powershell
$gameDir = 'C:\Program Files (x86)\Steam\steamapps\common\Football Manager 27'
.\tools\scripts\build_native.ps1 -GameDir $gameDir
.\tools\scripts\deploy_native_plugin.ps1 -GameDir $gameDir
```

Run these commands from the project root and set `$gameDir` to your own Steam library's game folder. Exit FM normally before deployment.

This plugin adapts UI/profile-binding and portrait-capture techniques from Rob Macrae's **RegenerateFM**, including `PortraitMenu.cs`, `Profiles.cs`, `Language.cs`, `KeyDialog.cs`, `Generation.cs` and `RegenerateFM.Core/Png.cs`. The skin-tone descriptions use the shade mapping in `RegenerateFM.Core/Prompts.cs`. These adaptations were made for this project on 2026-11-30 and 2026-12-01. The adapted native plugin is under **GPL-3.0-or-later**. [Upstream commit](https://github.com/robdmac/RegenerateFM/tree/6a0a4f57d9acb30bb7fe3523ff54cd3e1c83af4b) · [License](COPYING) · [Upstream notice and additional terms](RegenerateFM-NOTICE.md)

Runtime packages, game binaries, generated interop, credentials, private events and build outputs are local dependencies or data, not public source artifacts.
