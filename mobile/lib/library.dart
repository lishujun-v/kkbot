import 'package:material_ui/material_ui.dart';
import 'link.dart';
import 'materials.dart';
import 'mobile_ui.dart';
import 'knowledge_inbox.dart';

class LibraryPage extends StatefulWidget {
  const LibraryPage(this.pc, {super.key});
  final Computer pc;
  @override
  State<LibraryPage> createState() => _LibraryState();
}

class _LibraryState extends State<LibraryPage> {
  int tab = 0;
  @override
  Widget build(BuildContext context) {
    final pc = widget.pc;
    final op = tab == 1 ? 'knowledge' : 'directory';
    final grant = tab == 1 ? '允许检索知识库' : '允许浏览工作目录';
    return Column(
      children: [
        SectionSwitch(
          labels: const ['交付物', '知识库', '工作目录'],
          selected: tab,
          onSelect: (index) => setState(() => tab = index),
        ),
        Expanded(
          child: !pc.ready
              ? const Center(child: Text('等待电脑连接'))
              : tab == 0
              ? MaterialsPage(
                  pc,
                  key: ValueKey((pc.target?['pin'], pc.history.anchor)),
                )
              : !pc.catalog.allowed.contains(op)
              ? Center(
                  child: Padding(
                    padding: const EdgeInsets.all(28),
                    child: Text('请在电脑端「设置 → 设备互联」为这台手机开启「$grant」。'),
                  ),
                )
              : _Browse(pc.catalog, op, key: ValueKey((pc.target?['pin'], op))),
        ),
      ],
    );
  }
}

class _Browse extends StatefulWidget {
  const _Browse(this.catalog, this.op, {super.key, this.initialNode});
  final Catalog catalog;
  final String op;
  final int? initialNode;
  @override
  State<_Browse> createState() => _BrowseState();
}

class _BrowseState extends State<_Browse> {
  final search = TextEditingController();
  final nodes = <int>[];
  final parts = <String>[];
  final items = <Data>[];
  final scroll = ScrollController();
  bool loading = false, failed = false;
  Data page = {};
  String query = '';
  bool get notes => widget.op == 'knowledge';

  @override
  void initState() {
    super.initState();
    if (widget.initialNode case final node?) nodes.add(node);
    load();
  }

  @override
  void dispose() {
    search.dispose();
    scroll.dispose();
    super.dispose();
  }

  Future<void> load({bool more = false}) async {
    if (loading) return;
    if (!more && scroll.hasClients) scroll.jumpTo(0);
    setState(() {
      if (!more) {
        items.clear();
        page = {};
      }
      loading = true;
      failed = false;
    });
    try {
      final result = await widget.catalog.read(widget.op, {
        if (!notes) 'parts': parts,
        if (notes && nodes.isEmpty) 'query': query,
        if (nodes.isNotEmpty) 'node': nodes.last,
        if (more) 'after': page['after'],
      });
      if (!mounted) return;
      page = result;
      items.addAll((page['items'] as List).cast<Data>());
    } catch (_) {
      failed = true;
    } finally {
      if (mounted) setState(() => loading = false);
    }
  }

  void submit() {
    query = search.text.trim();
    FocusScope.of(context).unfocus();
    load();
  }

  bool get canRead =>
      widget.catalog.allowed.contains('workspace_read') &&
      widget.catalog.pc.files.allowed;

  Widget row(Data item) {
    if (!notes) {
      final folder = item['folder'] == true;
      if (!folder && canRead) {
        return DeliveryTile(widget.catalog.pc, '', {
          ...item,
          'parts': [...parts, item['name']],
        });
      }
      return ListTile(
        leading: Icon(
          folder ? Icons.folder_outlined : Icons.description_outlined,
        ),
        title: Text(item['name']),
        trailing: folder
            ? const Icon(Icons.chevron_right)
            : Text("${item['size']} B"),
        onTap: !folder || loading
            ? null
            : () {
                parts.add(item['name']);
                load();
              },
      );
    }
    final tags = [
      if (item['relation'] != null)
        "${item['outgoing'] ? '→' : '←'} ${item['relation']}",
      item['category'],
      item['project'],
    ].whereType<String>().where((t) => t.isNotEmpty);
    return ListTile(
      title: Text(
        item['preview'],
        maxLines: 3,
        overflow: TextOverflow.ellipsis,
      ),
      subtitle: Text(tags.join(' · ')),
      trailing: const Icon(Icons.chevron_right),
      onTap: loading
          ? null
          : () {
              final node = item['node'] as int;
              if (widget.initialNode != null) {
                nodes.add(node);
                load();
                return;
              }
              FocusScope.of(context).unfocus();
              final catalog = widget.catalog;
              final pc = catalog.pc;
              final pin = pc.target?['pin'];
              Navigator.push<void>(
                context,
                MaterialPageRoute(
                  builder: (_) => GlassScaffold(
                    appBar: AppBar(title: const Text('知识详情')),
                    body: SafeArea(
                      child: ListenableBuilder(
                        listenable: pc,
                        builder: (_, _) =>
                            pc.ready &&
                                pc.target?['pin'] == pin &&
                                pc.catalog.allowed.contains('knowledge')
                            ? _Browse(catalog, 'knowledge', initialNode: node)
                            : const Center(child: Text('等待电脑连接或授权')),
                      ),
                    ),
                  ),
                ),
              );
            },
    );
  }

  @override
  Widget build(BuildContext context) {
    final nested = nodes.isNotEmpty || parts.isNotEmpty;
    return Column(
      children: [
        if (notes && !nested)
          Padding(
            padding: const EdgeInsets.fromLTRB(20, 4, 12, 8),
            child: Row(
              children: [
                Expanded(
                  child: TextField(
                    controller: search,
                    enabled: !loading,
                    textInputAction: TextInputAction.search,
                    onSubmitted: (_) => submit(),
                    maxLength: 128,
                    decoration: InputDecoration(
                      hintText: '搜索客观知识',
                      counterText: '',
                      suffixIcon: IconButton(
                        tooltip: '搜索',
                        icon: const Icon(Icons.search),
                        onPressed: loading ? null : submit,
                      ),
                    ),
                  ),
                ),
                if (widget.catalog.allowed.contains('knowledge_import'))
                  IconButton(
                    tooltip: '保存笔记',
                    icon: const Icon(Icons.note_add_outlined),
                    onPressed: () async {
                      if (await editKnowledge(context, widget.catalog.pc) ==
                              true &&
                          mounted) {
                        load();
                      }
                    },
                  ),
              ],
            ),
          ),
        if (!notes || nodes.length > 1)
          ListTile(
            leading: !nested
                ? const Icon(Icons.folder_open_outlined)
                : IconButton(
                    tooltip: '返回上一级',
                    icon: const Icon(Icons.arrow_back),
                    onPressed: loading
                        ? null
                        : () {
                            if (notes) {
                              nodes.removeLast();
                            } else {
                              parts.removeLast();
                            }
                            load();
                          },
                  ),
            title: Text(
              notes ? '返回关联来源' : ['工作目录', ...parts].join(' / '),
              maxLines: 2,
              overflow: TextOverflow.ellipsis,
            ),
            subtitle: notes
                ? null
                : Text(
                    canRead ? '轻点预览 · 长按保存到文件' : '请在电脑端开启「读取工作目录文件」和「传输附件和交付物」',
                  ),
            trailing: IconButton(
              tooltip: '刷新',
              icon: const Icon(Icons.refresh),
              onPressed: loading ? null : () => load(),
            ),
          ),
        if (!notes && widget.catalog.pc.files.working)
          LinearProgressIndicator(
            value: widget.catalog.pc.files.progress == 0
                ? null
                : widget.catalog.pc.files.progress,
          ),
        Expanded(
          child: ListView.builder(
            controller: scroll,
            keyboardDismissBehavior: ScrollViewKeyboardDismissBehavior.onDrag,
            itemCount: items.length + 2,
            itemBuilder: (context, i) {
              if (i == 0) {
                if (page['content'] == null) return const SizedBox.shrink();
                final metadata = [page['category'], page['project']]
                    .whereType<String>()
                    .where((part) => part.isNotEmpty)
                    .join(' · ');
                final source = page['source'];
                return Padding(
                  padding: const EdgeInsets.all(20),
                  child: Column(
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: [
                      if (metadata.isNotEmpty)
                        Text(
                          metadata,
                          style: Theme.of(context).textTheme.labelMedium,
                        ),
                      const SizedBox(height: 10),
                      Glass(
                        margin: EdgeInsets.zero,
                        child: Padding(
                          padding: const EdgeInsets.all(16),
                          child: SelectionArea(child: Text(page['content'])),
                        ),
                      ),
                      if (page['truncated'] == true) const Text('仅显示前 8000 字'),
                      if (source is String && source.isNotEmpty) ...[
                        const SizedBox(height: 16),
                        Text(
                          '来源',
                          style: Theme.of(context).textTheme.titleSmall,
                        ),
                        SelectableText(source),
                      ],
                      const Divider(height: 32),
                      Text(
                        '关联知识',
                        style: Theme.of(context).textTheme.titleMedium,
                      ),
                    ],
                  ),
                );
              }
              if (i <= items.length) {
                return Glass(
                  margin: const EdgeInsets.symmetric(
                    horizontal: 16,
                    vertical: 4,
                  ),
                  child: row(items[i - 1]),
                );
              }
              if (loading) return const LinearProgressIndicator();
              if (failed || page['after'] != null) {
                return TextButton(
                  onPressed: () => load(more: page['after'] != null),
                  child: Text(failed ? '读取失败，点击重试' : '加载更多'),
                );
              }
              if (items.isEmpty) {
                return Center(
                  child: Text(
                    !notes
                        ? '目录为空'
                        : nested
                        ? '暂无关联知识'
                        : '没有找到知识条目',
                  ),
                );
              }
              return const SizedBox(height: 20);
            },
          ),
        ),
      ],
    );
  }
}
