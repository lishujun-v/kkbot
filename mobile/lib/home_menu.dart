import 'package:material_ui/material_ui.dart';

import 'mobile_ui.dart';

enum HomePage {
  conversation('对话'),
  tasks('任务'),
  library('资料'),
  settings('设备');

  const HomePage(this.label);
  final String label;
}

class HomeMenu extends StatelessWidget {
  const HomeMenu({
    super.key,
    required this.page,
    required this.onSelect,
    this.taskStatus,
  });
  final HomePage page;
  final ValueChanged<HomePage> onSelect;
  final String? taskStatus;

  @override
  Widget build(BuildContext context) {
    final colors = Theme.of(context).colorScheme;
    return SizedBox(
      height: 48,
      child: Stack(
        children: [
          Positioned.fill(
            child: AnimatedAlign(
              duration: motion(context, 240),
              curve: Curves.easeOutCubic,
              alignment: Alignment(
                2 * page.index / (HomePage.values.length - 1) - 1,
                0,
              ),
              child: FractionallySizedBox(
                widthFactor: 1 / HomePage.values.length,
                child: Container(
                  margin: const EdgeInsets.symmetric(horizontal: 2),
                  height: 34,
                  decoration: const ShapeDecoration(
                    color: lime,
                    shape: StadiumBorder(),
                  ),
                ),
              ),
            ),
          ),
          Row(
            children: [
              for (final item in HomePage.values)
                Expanded(
                  child: Semantics(
                    selected: page == item,
                    button: true,
                    hint: item == HomePage.tasks ? taskStatus : null,
                    child: InkWell(
                      customBorder: const StadiumBorder(),
                      onTap: () => onSelect(item),
                      child: Center(
                        child: Badge(
                          isLabelVisible:
                              item == HomePage.tasks && taskStatus != null,
                          child: FittedBox(
                            fit: BoxFit.scaleDown,
                            child: Text(
                              item.label,
                              maxLines: 1,
                              style: TextStyle(
                                color: item == page ? plum : colors.onSurface,
                                fontSize: 16,
                                fontWeight: item == page
                                    ? FontWeight.w700
                                    : FontWeight.w500,
                              ),
                            ),
                          ),
                        ),
                      ),
                    ),
                  ),
                ),
            ],
          ),
        ],
      ),
    );
  }
}
