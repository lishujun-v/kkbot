import 'glass.dart';
import 'package:material_ui/material_ui.dart';

Future<T?> composerSheet<T>(BuildContext context, WidgetBuilder builder) =>
    showModalBottomSheet<T>(
      context: context,
      showDragHandle: false,
      isScrollControlled: true,
      backgroundColor: Colors.transparent,
      builder: (ctx) => SafeArea(
        minimum: const EdgeInsets.all(10),
        child: Glass(
          blur: true,
          radius: 24,
          child: SingleChildScrollView(
            padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 6),
            child: builder(ctx),
          ),
        ),
      ),
    );

class ComposerRow extends StatelessWidget {
  const ComposerRow(this.items, {super.key});
  final List<Widget> items;
  @override
  Widget build(BuildContext context) => Row(
    children: [
      for (final item in items)
        Expanded(
          child: Padding(
            padding: const EdgeInsets.symmetric(horizontal: 2),
            child: item,
          ),
        ),
    ],
  );
}

class ComposerButton extends StatelessWidget {
  const ComposerButton(
    this.icon,
    this.label,
    this.action, {
    this.selected = false,
    this.hint,
    super.key,
  });
  final IconData icon;
  final String label;
  final String? hint;
  final VoidCallback? action;
  final bool selected;
  @override
  Widget build(BuildContext context) {
    final colors = Theme.of(context).colorScheme;
    return Tooltip(
      message: hint ?? label,
      child: TextButton.icon(
        onPressed: action,
        icon: Icon(icon, size: 16),
        label: Text(label, maxLines: 1, overflow: TextOverflow.ellipsis),
        style: TextButton.styleFrom(
          textStyle: const TextStyle(fontSize: 13, fontWeight: FontWeight.w600),
          padding: const EdgeInsets.symmetric(horizontal: 5),
          minimumSize: const Size(0, 36),
          foregroundColor: selected ? colors.onPrimary : colors.onSurface,
          backgroundColor: selected
              ? colors.primary
              : colors.secondaryContainer.withValues(alpha: .72),
        ),
      ),
    );
  }
}

Future<T?> composerSources<T>(
  BuildContext context,
  String caption,
  List<(T, IconData, String)> choices,
) => composerSheet<T>(
  context,
  (ctx) => Column(
    mainAxisSize: MainAxisSize.min,
    children: [
      ComposerRow([
        for (final (id, icon, label) in choices)
          ComposerButton(icon, label, () => Navigator.pop(ctx, id)),
      ]),
      Padding(
        padding: const EdgeInsets.only(bottom: 6),
        child: Text(caption, style: Theme.of(ctx).textTheme.bodySmall),
      ),
    ],
  ),
);
