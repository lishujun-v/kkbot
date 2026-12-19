import 'dart:math' as math;
import 'package:material_ui/material_ui.dart';
import 'mobile_ui.dart';

enum HomePage {
  conversation('对话'),
  tasks('任务'),
  library('资料'),
  settings('设备');

  const HomePage(this.label);
  final String label;

  // Keep the task alert indices independent of the visual tab order.
  static const swipeOrder = [settings, tasks, conversation, library];
  int get position => swipeOrder.indexOf(this);
}

class HomeMenu extends StatelessWidget {
  const HomeMenu({
    super.key,
    required this.page,
    required this.onSelect,
    required this.online,
    required this.status,
    required this.onNew,
    required this.working,
    this.taskStatus,
  });
  final HomePage page;
  final ValueChanged<HomePage> onSelect;
  final bool online;
  final String status;
  final VoidCallback? onNew;
  final bool working;
  final String? taskStatus;

  @override
  Widget build(BuildContext context) {
    final colors = Theme.of(context).colorScheme;
    final duration = motion(context, 220);

    Widget tab(HomePage item) {
      final selected = item == page;
      final color = selected ? colors.onPrimary : colors.onSurface;
      final chat = item == HomePage.conversation;
      Widget content;
      if (chat) {
        content = AnimatedScale(
          duration: duration,
          curve: Curves.easeOutCubic,
          scale: selected ? 1 : .88,
          child: Stack(
            clipBehavior: Clip.none,
            children: [
              if (working && !MediaQuery.disableAnimationsOf(context))
                const _WorkingCat()
              else
                const BotAvatar(36),
              Positioned(
                right: -2,
                bottom: -1,
                child: Container(
                  width: 12,
                  height: 12,
                  decoration: BoxDecoration(
                    color: online ? const Color(0xff32bd64) : colors.outline,
                    shape: BoxShape.circle,
                    border: Border.all(width: 2, color: colors.surface),
                  ),
                ),
              ),
            ],
          ),
        );
      } else if (item == HomePage.settings) {
        content = Tooltip(
          message: '设备',
          child: Icon(Icons.devices_rounded, size: 22, color: color),
        );
      } else {
        content = Badge(
          isLabelVisible: item == HomePage.tasks && taskStatus != null,
          child: FittedBox(
            fit: BoxFit.scaleDown,
            child: Text(
              item.label,
              maxLines: 1,
              style: Theme.of(context).textTheme.titleMedium?.copyWith(
                color: color,
                fontSize: 16,
                fontWeight: selected ? FontWeight.w700 : FontWeight.w500,
              ),
            ),
          ),
        );
      }
      return Expanded(
        child: Semantics(
          button: true,
          selected: selected,
          label: chat ? '对话' : null,
          hint: chat
              ? status
              : item == HomePage.tasks
              ? taskStatus
              : null,
          child: InkWell(
            customBorder: const StadiumBorder(),
            onTap: () => onSelect(item),
            child: Center(
              child: AnimatedContainer(
                duration: duration,
                curve: Curves.easeOutCubic,
                width: chat
                    ? 44
                    : item == HomePage.settings
                    ? 40
                    : 58,
                height: chat ? 44 : 36,
                decoration: BoxDecoration(
                  borderRadius: BorderRadius.circular(chat ? 15 : 20),
                  color: selected
                      ? (chat
                            ? colors.primary.withValues(alpha: .14)
                            : colors.primary)
                      : Colors.transparent,
                  border: Border.all(
                    color: selected
                        ? (chat ? colors.primary : const Color(0x66ffffff))
                        : Colors.transparent,
                    width: 1.5,
                  ),
                  boxShadow: [
                    if (selected)
                      BoxShadow(
                        color: colors.primary.withValues(alpha: .20),
                        blurRadius: 10,
                        offset: const Offset(0, 2),
                      ),
                  ],
                ),
                child: Center(child: content),
              ),
            ),
          ),
        ),
      );
    }

    return SizedBox(
      height: 48,
      child: Row(
        children: [
          for (final item in HomePage.swipeOrder) tab(item),
          Expanded(
            child: Center(
              child: IconButton(
                tooltip: '新建会话',
                icon: const Icon(Icons.edit_square, size: 22),
                color: colors.onSurface,
                onPressed: onNew,
              ),
            ),
          ),
        ],
      ),
    );
  }
}

class _WorkingCat extends StatefulWidget {
  const _WorkingCat();
  @override
  State<_WorkingCat> createState() => _WorkingCatState();
}

class _WorkingCatState extends State<_WorkingCat>
    with SingleTickerProviderStateMixin {
  late final AnimationController beats = AnimationController(
    vsync: this,
    duration: const Duration(milliseconds: 1200),
  )..repeat();

  @override
  void dispose() {
    beats.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) => AnimatedBuilder(
    animation: beats,
    child: const RepaintBoundary(child: BotAvatar(36)),
    builder: (_, child) {
      final t = beats.value * 2 * math.pi;
      final bounce = math.sin(t * 4);
      return Transform.translate(
        offset: Offset(math.sin(t * 2) * 1.2, bounce * 1.9),
        child: Transform.rotate(
          angle: math.sin(t * 2) * .14,
          child: Transform.scale(
            scaleX: 1 + .035 * bounce,
            scaleY: 1 - .05 * bounce,
            child: child,
          ),
        ),
      );
    },
  );
}

class WorkToast extends StatelessWidget {
  const WorkToast(this.status, {super.key});
  final String? status;

  @override
  Widget build(BuildContext context) => AnimatedSize(
    duration: motion(context, 180),
    curve: Curves.easeOutCubic,
    alignment: Alignment.topCenter,
    child: status == null
        ? const SizedBox.shrink()
        : Semantics(
            liveRegion: true,
            child: Glass(
              margin: const EdgeInsets.fromLTRB(20, 2, 20, 6),
              padding: const EdgeInsets.symmetric(horizontal: 13, vertical: 5),
              radius: 16,
              blur: true,
              child: AnimatedSwitcher(
                duration: motion(context, 140),
                child: Text(
                  status!,
                  key: ValueKey(status),
                  maxLines: 1,
                  overflow: TextOverflow.ellipsis,
                  style: Theme.of(context).textTheme.labelMedium?.copyWith(
                    color: Theme.of(context).colorScheme.primary,
                    fontWeight: FontWeight.w600,
                  ),
                ),
              ),
            ),
          ),
  );
}
