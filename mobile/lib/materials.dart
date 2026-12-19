import 'dart:convert';
import 'composer_sheet.dart';
import 'package:flutter/foundation.dart';
import 'package:flutter/services.dart';
import 'package:flutter_markdown_plus/flutter_markdown_plus.dart';
import 'mobile_ui.dart';
import 'package:file_picker/file_picker.dart';
import 'package:image_picker/image_picker.dart';
import 'package:material_ui/material_ui.dart';
import 'link.dart';

typedef Attachment = ({String name, Uint8List bytes});

Future<Attachment?> pickAttachment(BuildContext context) async {
  final source = await composerSources<int>(context, '每次可发送一个附件，最大 10 MB', [
    (0, Icons.photo_outlined, '相册'),
    (1, Icons.camera_alt_outlined, '拍照'),
    (2, Icons.folder_outlined, '文件'),
  ]);
  if (source == null) return null;
  String name;
  Uint8List bytes;
  if (source == 2) {
    final file = (await FilePicker.pickFiles()).firstOrNull;
    if (file == null) return null;
    if ((await file.length() ?? Transfers.limit + 1) > Transfers.limit) {
      throw const FormatException();
    }
    name = file.name;
    bytes = await file.readAsBytes();
  } else {
    final photo = await ImagePicker().pickImage(
      source: source == 1 ? ImageSource.camera : ImageSource.gallery,
      maxWidth: 3072,
      maxHeight: 3072,
      imageQuality: 90,
      requestFullMetadata: false,
    );
    if (photo == null) return null;
    if (await photo.length() > Transfers.limit) throw const FormatException();
    name = photo.name;
    bytes = await photo.readAsBytes();
    if (bytes.length > 2 && bytes[0] == 255 && bytes[1] == 216) {
      name = '${name.split('.').first}.jpg';
    }
  }
  if (bytes.isEmpty || bytes.length > Transfers.limit) {
    throw const FormatException();
  }
  name = name
      .replaceAll(RegExp(r'[^\p{L}\p{N} ().+_-]', unicode: true), '_')
      .replaceAll(RegExp(r'^[ .]+|[ .]+$'), '');
  if (name.isEmpty || utf8.encode(name).length > 200) {
    throw const FormatException();
  }
  return (name: name, bytes: bytes);
}

Future<void> openDelivery(
  BuildContext context,
  Computer pc,
  String id,
  Data item, {
  bool save = false,
}) async {
  final pin = pc.target?['pin'];
  try {
    final bytes = item['parts'] != null
        ? await pc.files.workspace(
            (item['parts'] as List).cast<String>(),
            item['revision'],
          )
        : await pc.files.download(id, item['file']);
    if (!context.mounted || !pc.files.allowed || pin != pc.target?['pin']) {
      return;
    }
    final name = (item['name'] as String).split('/').last;
    if (save) {
      try {
        await FilePicker.saveFile(fileName: name, bytes: bytes);
      } catch (_) {
        if (context.mounted) {
          ScaffoldMessenger.of(
            context,
          ).showSnackBar(const SnackBar(content: Text('无法保存，请检查存储空间和权限')));
        }
      }
      return;
    }
    await Navigator.push(
      context,
      MaterialPageRoute<void>(builder: (_) => FilePreview(name, bytes)),
    );
  } catch (error) {
    if (context.mounted) {
      final hint = error is FileChanged
          ? '文件已更新或移走，请刷新列表'
          : !pc.ready
          ? '连接已断开，请重连后重试'
          : '读取失败，请刷新列表或检查电脑端文件权限';
      ScaffoldMessenger.of(context).showSnackBar(SnackBar(content: Text(hint)));
    }
  }
}

String _fileSize(int size) {
  if (size >= 1024 * 1024) {
    return '${(size / (1024 * 1024)).toStringAsFixed(1)} MB';
  }
  if (size >= 1024) return '${(size / 1024).ceil()} KB';
  return '$size B';
}

class DeliveryTile extends StatelessWidget {
  const DeliveryTile(this.pc, this.id, this.item, {super.key});
  final Computer pc;
  final String id;
  final Data item;

  @override
  Widget build(BuildContext context) {
    final name = (item['name'] as String).split('/').last;
    final size = item['size'] as int;
    final changed = item['status'] == 'changed';
    final latest = item['parts'] != null;
    final String? blocked = item['status'] == 'missing'
        ? '文件已移走或不可访问'
        : changed && !latest
        ? '文件已更新，原版本不可用'
        : size > Transfers.limit
        ? '超过 10 MB，请在电脑查看'
        : latest && item['revision'] == null
        ? '此文件不支持读取'
        : null;
    final enabled = pc.files.enabled && blocked == null;
    final image = _isImage(_extension(name));
    final colors = Theme.of(context).colorScheme;
    return ListTile(
      leading: Container(
        width: 40,
        height: 40,
        decoration: BoxDecoration(
          color: colors.secondaryContainer,
          borderRadius: BorderRadius.circular(10),
        ),
        child: Icon(
          image ? Icons.image_outlined : Icons.description_outlined,
          size: 19,
          color: colors.primary,
        ),
      ),
      title: Text(name, maxLines: 2, overflow: TextOverflow.ellipsis),
      subtitle: Text(
        blocked ??
            (changed ? '已更新 · 查看最新版 · ${_fileSize(size)}' : _fileSize(size)),
      ),
      trailing: blocked == null ? const Icon(Icons.chevron_right) : null,
      onLongPress: enabled
          ? () => openDelivery(context, pc, id, item, save: true)
          : null,
      onTap: enabled ? () => openDelivery(context, pc, id, item) : null,
    );
  }
}

/// Only reads metadata when the corresponding reply is explicitly expanded.
class ReplyDeliveries extends StatefulWidget {
  const ReplyDeliveries(this.pc, this.turn, {super.key});
  final Computer pc;
  final Turn turn;

  @override
  State<ReplyDeliveries> createState() => _ReplyDeliveriesState();
}

class _ReplyDeliveriesState extends State<ReplyDeliveries> {
  List<Data>? items;
  bool loading = false, failed = false, expanded = false;

  Future<void> toggle() async {
    if (expanded && !failed) {
      setState(() => expanded = false);
      return;
    }
    setState(() => expanded = true);
    if (items != null || loading || !widget.pc.files.enabled) return;
    setState(() {
      loading = true;
      failed = false;
    });
    try {
      final result = await widget.pc.files.list(widget.turn.id);
      if (mounted) setState(() => items = result);
    } catch (_) {
      if (mounted) setState(() => failed = true);
    } finally {
      if (mounted) setState(() => loading = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    final files = widget.pc.files;
    if (!files.allowed) return const SizedBox.shrink();
    return Column(
      children: [
        ListTile(
          leading: const Icon(Icons.folder_open_outlined),
          title: Text(failed ? '读取交付物失败，点击重试' : '查看交付物'),
          trailing: Icon(expanded ? Icons.expand_less : Icons.expand_more),
          onTap: files.enabled || (expanded && !loading && !failed)
              ? toggle
              : null,
        ),
        if (expanded && loading) const LinearProgressIndicator(),
        if (expanded && items?.isEmpty == true)
          const ListTile(title: Text('没有可用的交付文件')),
        if (expanded)
          for (final item in items ?? const <Data>[])
            DeliveryTile(widget.pc, widget.turn.id, item),
      ],
    );
  }
}

class MaterialsPage extends StatefulWidget {
  const MaterialsPage(this.pc, {super.key});
  final Computer pc;
  @override
  State<MaterialsPage> createState() => _MaterialsState();
}

class _MaterialsState extends State<MaterialsPage> {
  static const pageSize = 4;
  final files = <({String message, Data item})>[];
  final checked = <String>{};
  bool loading = false, failed = false;

  Iterable<Turn> get unchecked => widget.pc.turns.reversed.where(
    (turn) =>
        turn.done && turn.text.contains('](') && !checked.contains(turn.id),
  );

  @override
  void initState() {
    super.initState();
    WidgetsBinding.instance.addPostFrameCallback((_) {
      if (mounted) load();
    });
  }

  Future<void> load({bool refresh = false}) async {
    final pc = widget.pc;
    if (loading || !pc.files.enabled) return;
    setState(() {
      loading = true;
      failed = false;
      if (refresh) {
        files.clear();
        checked.clear();
      }
    });
    final batch = unchecked.take(pageSize).toList();
    try {
      for (final turn in batch) {
        if (!mounted || !pc.files.enabled) break;
        final items = await pc.files.list(turn.id);
        if (!mounted) return;
        setState(() {
          checked.add(turn.id);
          files.addAll(items.map((item) => (message: turn.id, item: item)));
        });
      }
    } catch (_) {
      if (mounted) setState(() => failed = true);
    } finally {
      if (mounted) setState(() => loading = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    final pc = widget.pc;
    if (!pc.files.allowed) {
      return const Center(
        child: Padding(
          padding: EdgeInsets.all(28),
          child: Text('请在电脑端「设置 → 设备互联」为这台手机开启「允许传输附件和交付物」。'),
        ),
      );
    }
    final more = unchecked.isNotEmpty;
    return RefreshIndicator(
      onRefresh: () => load(refresh: true),
      child: ListView.builder(
        physics: const AlwaysScrollableScrollPhysics(),
        padding: const EdgeInsets.fromLTRB(20, 0, 20, 16),
        itemCount: files.length + 2,
        itemBuilder: (context, index) {
          if (index == 0) {
            return ListTile(
              contentPadding: EdgeInsets.zero,
              title: Text(
                '最近交付',
                style: Theme.of(context).textTheme.labelLarge,
              ),
              trailing: IconButton(
                tooltip: '刷新交付物',
                onPressed: pc.files.enabled && !loading
                    ? () => load(refresh: true)
                    : null,
                icon: const Icon(Icons.refresh),
              ),
            );
          }
          if (index <= files.length) {
            final row = files[index - 1];
            return Glass(
              margin: const EdgeInsets.symmetric(horizontal: 16, vertical: 4),
              child: DeliveryTile(pc, row.message, row.item),
            );
          }
          return Column(
            crossAxisAlignment: CrossAxisAlignment.stretch,
            children: [
              if (loading || pc.files.working)
                LinearProgressIndicator(
                  value: pc.files.progress == 0 ? null : pc.files.progress,
                )
              else if (failed || more)
                TextButton(
                  onPressed: pc.files.enabled ? load : null,
                  child: Text(failed ? '读取失败，点击重试' : '加载更多交付物'),
                )
              else if (files.isEmpty)
                const ListTile(title: Text('当前会话暂无交付物')),
              if (!loading && pc.history.earlier != null)
                TextButton(
                  onPressed: pc.history.enabled && pc.history.anchor != null
                      ? () => pc.history.open(pc.history.anchor!, older: true)
                      : null,
                  child: const Text('加载更早的任务'),
                ),
            ],
          );
        },
      ),
    );
  }
}

String _extension(String name) => name.split('.').last.toLowerCase();
bool _isImage(String ext) =>
    const ['png', 'jpg', 'jpeg', 'gif', 'webp'].contains(ext);

class FilePreview extends StatefulWidget {
  const FilePreview(this.name, this.bytes, {super.key});
  final String name;
  final Uint8List bytes;

  @override
  State<FilePreview> createState() => _FilePreviewState();
}

class _FilePreviewState extends State<FilePreview> {
  static const shareChannel = MethodChannel('kkbot/file_share');
  late final ext = _extension(widget.name);
  bool get isMarkdown => ext == 'md' || ext == 'markdown';
  bool source = false, exporting = false;
  late final text =
      utf8.decode(
        Uint8List.sublistView(
          widget.bytes,
          0,
          widget.bytes.length.clamp(0, 128000),
        ),
        allowMalformed: true,
      ) +
      (widget.bytes.length > 128000 ? '\n… 保存后查看全文' : '');

  Future<void> export({required bool share}) async {
    if (exporting) return;
    setState(() => exporting = true);
    try {
      if (share) {
        await shareChannel.invokeMethod<void>('share', {
          'name': widget.name,
          'bytes': widget.bytes,
        });
      } else {
        await FilePicker.saveFile(fileName: widget.name, bytes: widget.bytes);
      }
    } catch (_) {
      if (mounted) {
        ScaffoldMessenger.of(context).showSnackBar(
          SnackBar(content: Text(share ? '无法分享文件' : '无法保存，请检查存储空间和权限')),
        );
      }
    } finally {
      if (mounted) setState(() => exporting = false);
    }
  }

  Widget preview() {
    const fallback = Center(child: Text('请保存到文件后用其他应用打开'));
    if (_isImage(ext)) {
      return InteractiveViewer(
        child: Center(
          child: Image.memory(
            widget.bytes,
            cacheWidth: 1600,
            errorBuilder: (_, _, _) => fallback,
          ),
        ),
      );
    }
    if (isMarkdown && !source) {
      return Markdown(
        padding: const EdgeInsets.all(20),
        data: text,
        selectable: true,
        imageBuilder: (_, _, alt) =>
            Text('〔${alt?.isNotEmpty == true ? alt : "图片"}〕'),
      );
    }
    if (isMarkdown ||
        const [
          'txt',
          'json',
          'csv',
          'html',
          'py',
          'js',
          'yaml',
          'log',
        ].contains(ext)) {
      return SingleChildScrollView(
        key: const PageStorageKey('source'),
        padding: const EdgeInsets.all(20),
        child: SelectableText(
          text,
          style: const TextStyle(fontFamily: 'monospace'),
        ),
      );
    }
    return fallback;
  }

  @override
  Widget build(BuildContext context) => GlassScaffold(
    appBar: AppBar(
      title: const Text('文件预览'),
      actions: [
        if (defaultTargetPlatform == TargetPlatform.iOS)
          IconButton(
            tooltip: '分享文件',
            icon: const Icon(Icons.ios_share),
            onPressed: exporting ? null : () => export(share: true),
          ),
      ],
    ),
    body: SafeArea(
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          ListTile(
            contentPadding: const EdgeInsets.symmetric(horizontal: 20),
            title: Text(
              widget.name,
              maxLines: 2,
              overflow: TextOverflow.ellipsis,
              style: Theme.of(context).textTheme.titleLarge,
            ),
            subtitle: Text(
              '${ext.toUpperCase()} · ${_fileSize(widget.bytes.length)}',
            ),
          ),
          if (isMarkdown)
            SectionSwitch(
              labels: const ['渲染', '源码'],
              selected: source ? 1 : 0,
              onSelect: (index) => setState(() => source = index == 1),
            ),
          Expanded(child: preview()),
          Padding(
            padding: const EdgeInsets.fromLTRB(20, 4, 20, 8),
            child: OutlinedButton.icon(
              icon: const Icon(Icons.download_outlined),
              label: Text(_isImage(ext) ? '保存图片到文件' : '保存到文件'),
              onPressed: exporting ? null : () => export(share: false),
            ),
          ),
        ],
      ),
    ),
  );
}
