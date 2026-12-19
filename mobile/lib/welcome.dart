import 'package:material_ui/material_ui.dart';
import 'mobile_ui.dart';

class ChatStart extends StatelessWidget {
  const ChatStart({super.key, required this.onPrompt});
  final ValueChanged<String>? onPrompt;

  static const prompts = [
    (Icons.checklist_rounded, '梳理今日待办', '帮我梳理今天的待办事项，按优先级排序。', lime),
    (
      Icons.auto_awesome_rounded,
      '一起头脑风暴',
      '帮我想三个不同的创意方向，主题是',
      Color(0xffffc5a6),
    ),
    (
      Icons.edit_note_rounded,
      '润色一段文字',
      '帮我润色下面这段文字，保留原意，让表达更自然：',
      Color(0xffc9bcff),
    ),
  ];

  @override
  Widget build(BuildContext context) {
    final colors = Theme.of(context).colorScheme;
    return Center(
      child: SingleChildScrollView(
        padding: const EdgeInsets.symmetric(horizontal: 22, vertical: 18),
        child: ConstrainedBox(
          constraints: const BoxConstraints(maxWidth: 440),
          child: Column(
            children: [
              const BotAvatar(76),
              const SizedBox(height: 22),
              const Text(
                '你好，我是 KKBot',
                textAlign: TextAlign.center,
                style: TextStyle(
                  fontWeight: FontWeight.w800,
                  fontSize: 28,
                  letterSpacing: -.8,
                ),
              ),
              const SizedBox(height: 6),
              Text(
                '想让电脑上的 KKBot 做什么？',
                style: TextStyle(color: colors.onSurfaceVariant, fontSize: 15),
              ),
              const SizedBox(height: 24),
              for (final (i, item) in prompts.indexed)
                Reveal(
                  delay: .13 * (i + 1),
                  child: Padding(
                    padding: const EdgeInsets.only(bottom: 9),
                    child: Glass(
                      radius: 22,
                      child: ListTile(
                        shape: RoundedRectangleBorder(
                          borderRadius: BorderRadius.circular(20),
                        ),
                        contentPadding: const EdgeInsets.symmetric(
                          horizontal: 12,
                        ),
                        leading: IconTile(item.$1, item.$4),
                        title: Text(
                          item.$2,
                          style: const TextStyle(
                            fontWeight: FontWeight.w600,
                            fontSize: 15,
                          ),
                        ),
                        trailing: Icon(
                          Icons.north_west_rounded,
                          size: 19,
                          color: colors.onSurfaceVariant,
                        ),
                        onTap: onPrompt == null
                            ? null
                            : () => onPrompt!(item.$3),
                      ),
                    ),
                  ),
                ),
            ],
          ),
        ),
      ),
    );
  }
}

class IconTile extends StatelessWidget {
  const IconTile(this.icon, this.color, {super.key});
  final IconData icon;
  final Color color;
  @override
  Widget build(BuildContext context) => Container(
    width: 36,
    height: 36,
    decoration: BoxDecoration(
      gradient: LinearGradient(
        begin: Alignment.topLeft,
        end: Alignment.bottomRight,
        colors: [Color.lerp(color, Colors.white, .4)!, color],
      ),
      border: Border.all(color: Colors.white60),
      borderRadius: BorderRadius.circular(12),
    ),
    child: Icon(icon, color: plum, size: 21),
  );
}

class PairSteps extends StatelessWidget {
  const PairSteps({super.key});

  @override
  Widget build(BuildContext context) => Glass(
    margin: EdgeInsets.zero,
    child: Padding(
      padding: const EdgeInsets.symmetric(vertical: 8),
      child: Column(
        children: [
          for (final (i, step) in const [
            (
              Icons.desktop_mac_rounded,
              '在电脑打开 KKBot',
              '进入「设置 → 设备互联」',
              Color(0xffc9bcff),
            ),
            (Icons.qr_code_rounded, '选择「添加设备」', '在电脑上显示配对二维码', lime),
            (
              Icons.verified_user_outlined,
              '扫码并核对配对码',
              '在电脑上允许这台手机连接',
              Color(0xffffc5a6),
            ),
          ].indexed)
            Reveal(
              delay: .13 * (i + 1),
              child: ListTile(
                leading: IconTile(step.$1, step.$4),
                title: Text(
                  step.$2,
                  style: const TextStyle(fontWeight: FontWeight.w600),
                ),
                subtitle: Text(step.$3),
              ),
            ),
        ],
      ),
    ),
  );
}
