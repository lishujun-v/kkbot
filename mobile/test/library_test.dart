import 'package:flutter_test/flutter_test.dart';
import 'package:kkbot_mobile/library.dart';
import 'package:kkbot_mobile/link.dart';
import 'package:material_ui/material_ui.dart';

class FixtureCatalog extends Catalog {
  FixtureCatalog(super.pc);
  final requests = <String>[];

  @override
  Future<Data> read(String op, Data fields) async {
    requests.add(op);
    if (op == 'directory') {
      return {
        'items': [
          if ((fields['parts'] as List).isEmpty)
            {'folder': true, 'name': '项目'}
          else
            {'folder': false, 'name': '说明.md', 'size': 40},
        ],
      };
    }
    if (fields['node'] == 1) return {'content': '详情内容', 'items': []};
    return {
      'items': [
        {'node': 1, 'preview': '测试知识'},
      ],
    };
  }
}

class FixtureComputer extends Computer {
  late final _fixture = FixtureCatalog(this);
  @override
  Catalog get catalog => _fixture;
}

void main() {
  testWidgets('资料页独立授权、详情及目录返回', (tester) async {
    tester.view.physicalSize = const Size(390, 844);
    tester.view.devicePixelRatio = 1;
    addTearDown(tester.view.reset);
    final pc = FixtureComputer()..ready = true;
    pc.catalog.allowed.add('knowledge');
    addTearDown(pc.dispose);
    await tester.pumpWidget(MaterialApp(home: Scaffold(body: LibraryPage(pc))));
    Future<void> tap(String text) async {
      await tester.tap(find.text(text));
      await tester.pumpAndSettle();
    }

    expect((pc.catalog as FixtureCatalog).requests, isEmpty);
    await tap('知识库');
    expect((pc.catalog as FixtureCatalog).requests, ['knowledge']);
    await tap('测试知识');
    expect(find.text('详情内容'), findsOneWidget);
    await tester.pageBack();
    await tester.pumpAndSettle();
    await tap('工作目录');
    expect(find.textContaining('允许浏览工作目录'), findsOneWidget);
    pc.catalog.allowed.add('directory');
    await tap('交付物');
    await tap('工作目录');
    await tap('项目');
    expect(find.text('说明.md'), findsOneWidget);
    await tester.tap(find.byTooltip('返回上一级'));
    await tester.pumpAndSettle();
    expect(find.text('项目'), findsOneWidget);
  });
}
