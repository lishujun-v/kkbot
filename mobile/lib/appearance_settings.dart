import 'package:image_picker/image_picker.dart';
import 'package:material_ui/material_ui.dart';
import 'appearance.dart';
import 'composer_sheet.dart';

class AppearanceSettings extends StatelessWidget {
  const AppearanceSettings({super.key});
  static const modes = {
    ThemeMode.system: '跟随系统',
    ThemeMode.light: '浅色',
    ThemeMode.dark: '深色',
  };

  Future<void> change(
    BuildContext context,
    Appearance prefs,
    bool theme,
  ) async {
    if (prefs.saving) return;
    prefs.saving = true;
    try {
      if (theme) {
        final choice = await composerSources<ThemeMode>(context, '选择此设备的主题', [
          (ThemeMode.light, Icons.light_mode_outlined, '浅色'),
          (ThemeMode.dark, Icons.dark_mode_outlined, '深色'),
          (ThemeMode.system, Icons.brightness_auto_outlined, '跟随系统'),
        ]);
        if (choice != null) await prefs.setMode(choice);
      } else {
        final custom = await composerSources<bool>(context, '背景图片仅保存在此设备', [
          (true, Icons.photo_library_outlined, '从相册选择'),
          (false, Icons.restore, '恢复默认'),
        ]);
        if (custom == null) return;
        if (!custom) {
          await prefs.setWallpaper(null);
          return;
        }
        final photo = await ImagePicker().pickImage(
          source: ImageSource.gallery,
          maxWidth: 2048,
          maxHeight: 2048,
          imageQuality: 90,
          requestFullMetadata: false,
        );
        if (photo != null) await prefs.setWallpaper(await photo.readAsBytes());
      }
    } catch (_) {
      if (context.mounted) {
        ScaffoldMessenger.of(context).showSnackBar(
          SnackBar(content: Text(theme ? '无法保存主题' : '无法设置背景，请检查照片权限和可用空间')),
        );
      }
    } finally {
      prefs.saving = false;
    }
  }

  @override
  Widget build(BuildContext context) {
    final prefs = AppearanceScope.of(context);
    if (prefs == null) return const SizedBox.shrink();
    return Column(
      children: [
        ListTile(
          leading: const Icon(Icons.wallpaper_outlined),
          title: const Text('背景图片'),
          trailing: Row(
            mainAxisSize: MainAxisSize.min,
            children: [
              if (prefs.wallpaper case final image?)
                ClipRRect(
                  borderRadius: BorderRadius.circular(6),
                  child: Image(
                    image: image,
                    width: 32,
                    height: 32,
                    fit: BoxFit.cover,
                    errorBuilder: (_, _, _) =>
                        const Icon(Icons.broken_image_outlined),
                  ),
                )
              else
                const Text('默认'),
              const Icon(Icons.chevron_right),
            ],
          ),
          onTap: () => change(context, prefs, false),
        ),
        ListTile(
          leading: const Icon(Icons.contrast_rounded),
          title: const Text('主题'),
          trailing: Row(
            mainAxisSize: MainAxisSize.min,
            children: [
              Text(modes[prefs.mode]!),
              const Icon(Icons.chevron_right),
            ],
          ),
          onTap: () => change(context, prefs, true),
        ),
      ],
    );
  }
}
