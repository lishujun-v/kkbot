import 'package:flutter/services.dart' show SystemUiOverlayStyle;
import 'package:material_ui/material_ui.dart';
import 'glass.dart';
export 'glass.dart';

ThemeData mobileTheme(Brightness brightness) {
  final dark = brightness == Brightness.dark;
  final background = Color(dark ? 0xff0a1228 : 0xffeaf2ff);
  final surface = Color(dark ? 0xff101c35 : 0xffffffff);
  final ink = Color(dark ? 0xfff5f9ff : 0xff10203d);
  final muted = Color(dark ? 0xffd2e1fa : 0xff344968);
  final accent = Color(dark ? 0xff93cdff : 0xff0054bc);
  final tint = Color(dark ? 0xff354f78 : 0xffd7ebff);
  final line = Color(dark ? 0xff52678b : 0xffb1c8e3);
  final colors = ColorScheme.fromSeed(seedColor: accent, brightness: brightness)
      .copyWith(
        primary: accent,
        onPrimary: dark ? const Color(0xff05254a) : Colors.white,
        surface: surface,
        surfaceContainerLow: background,
        surfaceContainer: surface,
        surfaceContainerHigh: tint,
        surfaceContainerHighest: Color(dark ? 0xff233752 : 0xffe2edfc),
        onSurface: ink,
        onSurfaceVariant: muted,
        secondaryContainer: tint,
        onSecondaryContainer: ink,
        outline: muted,
        outlineVariant: line,
        tertiaryContainer: Color(dark ? 0xff493821 : 0xfff5ebd6),
        onTertiaryContainer: Color(dark ? 0xfff1c785 : 0xff754914),
        error: Color(dark ? 0xffffc1b7 : 0xff9a332b),
      );
  final shape = RoundedRectangleBorder(borderRadius: BorderRadius.circular(18));
  final overlay = surface.withValues(alpha: .96);
  final theme = ThemeData(
    dialogTheme: DialogThemeData(backgroundColor: overlay, shape: shape),
    menuTheme: MenuThemeData(
      style: MenuStyle(
        backgroundColor: WidgetStatePropertyAll(overlay),
        shape: WidgetStatePropertyAll(shape),
      ),
    ),
    iconTheme: IconThemeData(color: ink),
    useMaterial3: true,
    colorScheme: colors,
    scaffoldBackgroundColor: background,
    dividerColor: line,
    textSelectionTheme: TextSelectionThemeData(cursorColor: accent),
    appBarTheme: AppBarTheme(
      systemOverlayStyle: dark
          ? SystemUiOverlayStyle.light
          : SystemUiOverlayStyle.dark,
      elevation: 0,
      scrolledUnderElevation: 0,
      backgroundColor: Colors.transparent,
      foregroundColor: ink,
      surfaceTintColor: Colors.transparent,
      titleTextStyle: TextStyle(
        color: ink,
        fontSize: 18,
        fontWeight: FontWeight.w700,
      ),
    ),
    cardTheme: CardThemeData(elevation: 0, color: surface, shape: shape),
    popupMenuTheme: PopupMenuThemeData(color: overlay, shape: shape),
    bottomSheetTheme: BottomSheetThemeData(
      backgroundColor: overlay,
      modalBackgroundColor: overlay,
      shape: const RoundedRectangleBorder(
        borderRadius: BorderRadius.vertical(top: Radius.circular(28)),
      ),
    ),
    inputDecorationTheme: InputDecorationTheme(
      filled: true,
      fillColor: surface.withValues(alpha: .68),
      contentPadding: const EdgeInsets.symmetric(horizontal: 14, vertical: 12),
      border: OutlineInputBorder(
        borderRadius: BorderRadius.circular(12),
        borderSide: BorderSide(color: line),
      ),
      enabledBorder: OutlineInputBorder(
        borderRadius: BorderRadius.circular(12),
        borderSide: BorderSide(color: line),
      ),
    ),
    filledButtonTheme: FilledButtonThemeData(
      style: FilledButton.styleFrom(
        minimumSize: const Size(48, 48),
        shape: shape,
      ),
    ),
    outlinedButtonTheme: OutlinedButtonThemeData(
      style: OutlinedButton.styleFrom(
        minimumSize: const Size(48, 48),
        backgroundColor: surface.withValues(alpha: .38),
        side: BorderSide(color: line),
        shape: shape,
      ),
    ),
  );
  return theme;
}

class SectionSwitch extends StatelessWidget {
  const SectionSwitch({
    super.key,
    required this.labels,
    required this.selected,
    required this.onSelect,
  });
  final List<String> labels;
  final int selected;
  final ValueChanged<int> onSelect;

  @override
  Widget build(BuildContext context) {
    final colors = Theme.of(context).colorScheme;
    return Glass(
      margin: const EdgeInsets.fromLTRB(16, 12, 16, 8),
      padding: const EdgeInsets.all(4),
      radius: 28,
      blur: true,
      child: Row(
        children: [
          for (final (index, label) in labels.indexed)
            Expanded(
              child: Semantics(
                selected: selected == index,
                child: TextButton(
                  onPressed: () => onSelect(index),
                  style: TextButton.styleFrom(
                    minimumSize: const Size(0, 44),
                    padding: const EdgeInsets.symmetric(
                      horizontal: 4,
                      vertical: 8,
                    ),
                    backgroundColor: selected == index ? colors.primary : null,
                    foregroundColor: selected == index
                        ? colors.onPrimary
                        : colors.onSurfaceVariant,
                    shape: RoundedRectangleBorder(
                      borderRadius: BorderRadius.circular(22),
                    ),
                  ),
                  child: Text(label, textAlign: TextAlign.center),
                ),
              ),
            ),
        ],
      ),
    );
  }
}

class StatusLabel extends StatelessWidget {
  const StatusLabel(
    this.label, {
    super.key,
    this.attention = false,
    this.error = false,
  });
  final String label;
  final bool attention, error;

  @override
  Widget build(BuildContext context) {
    final colors = Theme.of(context).colorScheme;
    return DecoratedBox(
      decoration: BoxDecoration(
        color: error
            ? colors.errorContainer
            : attention
            ? colors.tertiaryContainer
            : colors.secondaryContainer,
        borderRadius: BorderRadius.circular(20),
      ),
      child: Padding(
        padding: const EdgeInsets.symmetric(horizontal: 9, vertical: 4),
        child: Text(
          label,
          style: Theme.of(context).textTheme.labelSmall?.copyWith(
            color: error
                ? colors.onErrorContainer
                : attention
                ? colors.onTertiaryContainer
                : colors.primary,
          ),
        ),
      ),
    );
  }
}

const lime = Color(0xffddf482);
const plum = Color(0xff302651);

Duration motion(BuildContext context, int milliseconds) =>
    MediaQuery.disableAnimationsOf(context)
    ? Duration.zero
    : Duration(milliseconds: milliseconds);

class Reveal extends StatelessWidget {
  const Reveal({super.key, required this.child, this.delay = 0});
  final Widget child;
  final double delay;

  @override
  Widget build(BuildContext context) => TweenAnimationBuilder<double>(
    duration: motion(context, (300 / (1 - delay)).round()),
    tween: Tween(begin: 0, end: 1),
    curve: Interval(delay, 1, curve: Curves.easeOutCubic),
    child: child,
    builder: (_, progress, content) => Opacity(
      opacity: progress,
      child: Transform.translate(
        offset: Offset(0, 14 * (1 - progress)),
        child: content,
      ),
    ),
  );
}

class BotAvatar extends StatelessWidget {
  const BotAvatar(this.size, {super.key});
  final double size;

  @override
  Widget build(BuildContext context) {
    final mark = Image.asset(
      'assets/kkbot-mark.png',
      width: size,
      height: size,
      excludeFromSemantics: true,
    );
    if (size < 60) return mark;
    return TweenAnimationBuilder<double>(
      duration: motion(context, 620),
      tween: Tween(begin: 0, end: 1),
      curve: Curves.easeOutBack,
      child: Stack(
        alignment: Alignment.center,
        children: [
          Transform.rotate(
            angle: .14,
            child: Container(
              width: size,
              height: size,
              decoration: BoxDecoration(
                color: Theme.of(
                  context,
                ).colorScheme.surface.withValues(alpha: .6),
                border: Border.all(color: Colors.white.withValues(alpha: .62)),
                borderRadius: BorderRadius.circular(size / 4),
                boxShadow: const [
                  BoxShadow(
                    color: Color(0x38224a8a),
                    blurRadius: 22,
                    offset: Offset(0, 10),
                  ),
                ],
              ),
            ),
          ),
          Transform.rotate(angle: -.085, child: mark),
        ],
      ),
      builder: (_, value, child) => Transform.rotate(
        angle: (value - 1) * .35,
        child: Transform.scale(scale: .8 + .2 * value, child: child),
      ),
    );
  }
}
