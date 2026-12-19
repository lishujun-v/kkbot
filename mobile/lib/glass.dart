import 'appearance.dart';
import 'dart:ui' show ImageFilter;
import 'package:material_ui/material_ui.dart';

/// Keep the wallpaper fixed while the scaffold resizes for the keyboard.
class GlassScaffold extends StatelessWidget {
  const GlassScaffold({super.key, required this.appBar, required this.body});
  final PreferredSizeWidget appBar;
  final Widget body;

  @override
  Widget build(BuildContext context) => Stack(
    fit: StackFit.expand,
    children: [
      RepaintBoundary(
        child: CustomPaint(
          painter: _Tide(Theme.of(context).brightness == Brightness.dark),
        ),
      ),
      if (AppearanceScope.of(context)?.wallpaper case final image?)
        RepaintBoundary(
          child: Image(
            image: image,
            fit: BoxFit.cover,
            color: Theme.of(context).brightness == Brightness.dark
                ? const Color(0x88051024)
                : const Color(0x77f3f7ff),
            colorBlendMode: BlendMode.srcATop,
            errorBuilder: (_, _, _) => const SizedBox.shrink(),
          ),
        ),
      Scaffold(backgroundColor: Colors.transparent, appBar: appBar, body: body),
    ],
  );
}

class _Tide extends CustomPainter {
  const _Tide(this.dark);
  final bool dark;

  @override
  void paint(Canvas canvas, Size size) {
    final w = size.width, h = size.height;
    final bounds = Offset.zero & size;
    Color tone(int light, int night) => Color(dark ? night : light);
    canvas.drawRect(
      bounds,
      Paint()
        ..shader = LinearGradient(
          begin: Alignment.topLeft,
          end: Alignment.bottomRight,
          colors: [
            tone(0xffb5dcff, 0xff142b58),
            tone(0xffedf3ff, 0xff090f23),
            tone(0xffd9ceff, 0xff28204f),
          ],
        ).createShader(bounds),
    );
    void glow(double x, double y, double radius, Color color) {
      final rect = Rect.fromCircle(
        center: Offset(x * w, y * h),
        radius: radius * size.shortestSide,
      );
      canvas.drawRect(
        bounds,
        Paint()
          ..shader = RadialGradient(
            colors: [color, color.withValues(alpha: 0)],
          ).createShader(rect),
      );
    }

    glow(.94, .1, .85, tone(0xffbba3ff, 0xff503887));
    glow(.02, .42, .78, tone(0xff8beae9, 0xff08566d));
    glow(.94, .75, .84, tone(0xff8cbfff, 0xff18479a));
    glow(.05, .98, .8, tone(0xfffbcde7, 0xff552d62));
    // Two translucent folds with a narrow, directional highlight at the crest.
    void fold(double start, double end, Color color) {
      final path = Path()
        ..moveTo(0, h * start)
        ..cubicTo(
          w * .56,
          h * (start - .04),
          w * .55,
          h * (end + .06),
          w,
          h * end,
        );
      canvas.drawPath(
        path,
        Paint()
          ..style = PaintingStyle.stroke
          ..strokeWidth = 1.2
          ..color = Colors.white.withValues(alpha: dark ? .15 : .55),
      );
      path
        ..lineTo(w, h)
        ..lineTo(0, h)
        ..close();
      canvas.drawPath(
        path,
        Paint()
          ..shader = LinearGradient(
            begin: Alignment.topLeft,
            end: Alignment.bottomRight,
            colors: [color, color.withValues(alpha: 0), color],
          ).createShader(path.getBounds()),
      );
    }

    fold(.56, .18, tone(0xaaffffff, 0x332dafff));
    fold(.89, .54, tone(0x99949eff, 0x442b1d89));
  }

  @override
  bool shouldRepaint(_Tide oldDelegate) => oldDelegate.dark != dark;
}

/// Use blur only on floating controls. Repeated list cells share the same
/// optical treatment without allocating a backdrop layer for every row.
class Glass extends StatelessWidget {
  const Glass({
    super.key,
    required this.child,
    this.radius = 22,
    this.blur = false,
    this.focused = false,
    this.color,
    this.margin = EdgeInsets.zero,
    this.padding = EdgeInsets.zero,
  });
  final Widget child;
  final double radius;
  final bool blur, focused;
  final Color? color;
  final EdgeInsetsGeometry margin, padding;

  @override
  Widget build(BuildContext context) {
    final colors = Theme.of(context).colorScheme;
    final dark = colors.brightness == Brightness.dark;
    final solid = MediaQuery.highContrastOf(context);
    final base = color ?? colors.surface;
    final edge = BorderRadius.circular(radius);
    final opacity = solid
        ? 1.0
        : color != null
        ? .94
        : blur
        ? .64
        : .57;
    Widget panel = DecoratedBox(
      decoration: BoxDecoration(
        gradient: LinearGradient(
          begin: Alignment.topLeft,
          end: Alignment.bottomRight,
          colors: [
            Color.alphaBlend(
              Colors.white.withValues(
                alpha: color != null
                    ? .045
                    : dark
                    ? .09
                    : .25,
              ),
              base.withValues(alpha: opacity),
            ),
            base.withValues(alpha: opacity),
            base.withValues(alpha: solid ? 1 : opacity + .06),
          ],
        ),
      ),
      child: Material(
        type: MaterialType.transparency,
        child: Padding(padding: padding, child: child),
      ),
    );
    if (blur && !solid) {
      panel = BackdropFilter(
        filter: ImageFilter.blur(sigmaX: 16, sigmaY: 16),
        child: panel,
      );
    }
    return AnimatedContainer(
      duration: MediaQuery.disableAnimationsOf(context)
          ? Duration.zero
          : const Duration(milliseconds: 180),
      margin: margin,
      decoration: BoxDecoration(
        borderRadius: edge,
        boxShadow: [
          BoxShadow(
            color: (focused ? colors.primary : const Color(0xff06193e))
                .withValues(
                  alpha: focused
                      ? .21
                      : dark
                      ? .22
                      : .09,
                ),
            offset: const Offset(0, 6),
            blurRadius: focused ? 22 : 15,
            spreadRadius: -3,
          ),
        ],
      ),
      foregroundDecoration: BoxDecoration(
        borderRadius: edge,
        border: Border.all(
          width: focused ? 1.5 : 1,
          color: focused
              ? colors.primary
              : Colors.white.withValues(alpha: dark ? .11 : .38),
        ),
      ),
      child: CustomPaint(
        foregroundPainter: focused ? null : _Rim(radius, dark),
        child: ClipRRect(borderRadius: edge, child: panel),
      ),
    );
  }
}

class _Rim extends CustomPainter {
  const _Rim(this.radius, this.dark);
  final double radius;
  final bool dark;

  @override
  void paint(Canvas canvas, Size size) {
    if (size.shortestSide < 2) return;
    final bounds = Offset.zero & size;
    final glint = Colors.white.withValues(alpha: dark ? .44 : .97);
    final shader = LinearGradient(
      begin: Alignment.topLeft,
      end: Alignment.bottomRight,
      colors: [glint, Colors.white10, Colors.white10, glint],
      stops: const [0, .36, .66, 1],
    ).createShader(bounds);
    canvas.drawRRect(
      RRect.fromRectAndRadius(
        bounds.deflate(.65),
        Radius.circular(radius - .65),
      ),
      Paint()
        ..shader = shader
        ..style = PaintingStyle.stroke
        ..strokeWidth = 1.3,
    );
  }

  @override
  bool shouldRepaint(_Rim oldDelegate) =>
      radius != oldDelegate.radius || dark != oldDelegate.dark;
}
