import 'welcome.dart';
import 'library.dart';
import 'home_menu.dart';
import 'mobile_ui.dart';
import 'task_alerts.dart';
import 'task_center.dart';
import 'dart:async';
import 'package:flutter/foundation.dart'
    show defaultTargetPlatform, TargetPlatform;
import 'package:flutter/services.dart'
    show MethodChannel, PlatformException, MissingPluginException;
import 'local_input.dart';
import 'voice_input.dart';
import 'package:material_ui/material_ui.dart';
import 'package:mobile_scanner/mobile_scanner.dart';
import 'link.dart';
import 'conversations.dart';
import 'composer_options.dart';
import 'knowledge_inbox.dart';
import 'materials.dart';
import 'computer_list.dart';

void main() => runApp(const KKBot());

class KKBot extends StatelessWidget {
  const KKBot({super.key});
  @override
  Widget build(BuildContext context) {
    return MaterialApp(
      title: 'KKBot',
      debugShowCheckedModeBanner: false,
      theme: mobileTheme(Brightness.light),
      darkTheme: mobileTheme(Brightness.dark),
      home: const Home(),
    );
  }
}

class Home extends StatefulWidget {
  const Home({super.key});
  @override
  State<Home> createState() => _HomeState();
}

class _HomeState extends State<Home> {
  final pc = Computer();
  late final TaskAlerts alerts;
  HomePage page = HomePage.conversation;
  final pages = PageController(keepPage: false);

  void navigate(HomePage destination) {
    if (!pages.hasClients) return;
    final duration = motion(context, 260);
    if (duration == Duration.zero ||
        (page.index - destination.index).abs() > 1) {
      pages.jumpToPage(destination.index);
    } else {
      pages.animateToPage(
        destination.index,
        duration: duration,
        curve: Curves.easeOutCubic,
      );
    }
  }

  void pageChanged(int index) {
    final destination = HomePage.values[index];
    FocusManager.instance.primaryFocus?.unfocus();
    inputFocus.unfocus();
    alerts.view(destination.index, alerts.foreground);
    setState(() => page = destination);
  }

  final drafts = <String, String>{};
  String get current => pc.history.anchor ?? 'new';
  Attachment? attachment;
  bool sending = false;
  ComposerOptions options = const ComposerOptions();
  static const shortcuts = MethodChannel('kkbot/shortcuts');
  bool shortcutOpen = false, restored = false;

  Future<void> acceptShortcut() async {
    if (!mounted ||
        !restored ||
        shortcutOpen ||
        !alerts.foreground ||
        sending ||
        recognizing ||
        pc.changing ||
        defaultTargetPlatform != TargetPlatform.iOS) {
      return;
    }
    shortcutOpen = true;
    try {
      final entry = await shortcuts.invokeMapMethod<String, String>('take');
      if (!mounted || entry == null) return;
      final text = entry['text']?.trim() ?? '';
      if (text.isEmpty) return;
      if (entry['action'] == 'chat') {
        navigate(HomePage.conversation);
        await reuse(text);
      } else if (entry['action'] == 'knowledge') {
        if (await editKnowledge(context, pc, text: text) == true) {
          notice('已保存至知识库');
        }
      }
    } on MissingPluginException {
      return;
    } on PlatformException {
      notice('无法读取快捷指令');
    } finally {
      shortcutOpen = false;
    }
  }

  Future<void> configureComposer() async {
    final pin = pc.target?['pin'];
    inputFocus.unfocus();
    final result = await showModalBottomSheet<SendSettings>(
      context: context,
      showDragHandle: true,
      isScrollControlled: true,
      builder: (_) => ListenableBuilder(
        listenable: pc,
        builder: (_, _) => ComposerSettings(pc, options),
      ),
    );
    if (mounted && result != null && pc.ready && pc.target?['pin'] == pin) {
      setState(() {
        options = result.options;
        pc.nextMode = pc.allowsMode(result.execution)
            ? result.execution
            : ExecutionMode.safe;
      });
    }
  }

  Future<void> reuse(String prompt) async {
    final pin = pc.target?['pin'];
    final thread = current;
    if (input.text.trim().isNotEmpty || attachment != null) {
      if (!await confirmSwitch('替换当前草稿？', '当前输入和待发送的附件将被替换。')) return;
    }
    if (!mounted ||
        sending ||
        recognizing ||
        thread != current ||
        pin != pc.target?['pin']) {
      return;
    }
    setState(() {
      input.text = String.fromCharCodes(prompt.runes.take(8000));
      input.selection = TextSelection.collapsed(offset: input.text.length);
      attachment = null;
    });
  }

  void notice(String text) {
    if (mounted) {
      ScaffoldMessenger.of(context).showSnackBar(SnackBar(content: Text(text)));
    }
  }

  bool recognizing = false, voiceMode = false;
  Future<void> capture(Future<String?> Function() read) async {
    if (recognizing || sending) return;
    final pin = pc.target?['pin'];
    final thread = current;
    setState(() => recognizing = true);
    try {
      final text = (await read())?.trim();
      if (!mounted || text == null) return;
      if (page != HomePage.conversation ||
          pin != pc.target?['pin'] ||
          thread != current) {
        notice('会话已变化，未插入识别结果');
      } else if (text.isEmpty) {
        notice('未识别到文字，请重试');
      } else if (!insertRecognition(input, text)) {
        notice('插入后将超过 8000 字，请缩小识别范围');
      }
    } on PlatformException catch (error) {
      notice(
        error.code == 'speech'
            ? error.message ?? '请检查麦克风权限'
            : '无法读取图片，请检查相机或相册权限',
      );
    } catch (_) {
      notice('识别失败，请重试或使用键盘输入');
    } finally {
      if (mounted) setState(() => recognizing = false);
    }
  }

  Future<void> attach() async {
    try {
      final pin = pc.target?['pin'];
      final thread = current;
      final file = await pickAttachment(context);
      if (mounted &&
          file != null &&
          pc.target?['pin'] == pin &&
          current == thread &&
          pc.files.enabled) {
        setState(() => attachment = file);
      }
    } on FormatException {
      notice('请选择不超过 10 MB 的非空文件，并检查文件名长度');
    } catch (_) {
      notice('无法读取文件，请检查相机或相册权限');
    }
  }

  Future<void> send() async {
    final prompt = input.text.trim();
    if (prompt.isEmpty || sending) return;
    final file = attachment;
    final thread = current;
    final pin = pc.target?['pin'];
    final sendingOptions = options;
    final sendingMode = pc.nextMode;
    final models = pc.catalog.allowed.contains('run_options');
    final workspaces = pc.catalog.allowed.contains('workspaces');
    if ((!models && (options.model != null || options.mode != null)) ||
        (!workspaces && options.workspace != null)) {
      setState(() => options = const ComposerOptions());
      notice('发送权限已变化，请检查选项后重试');
      return;
    }
    inputFocus.unfocus();
    setState(() => sending = true);
    try {
      final digest = file == null
          ? null
          : await pc.files.upload(file.name, file.bytes);
      if (!mounted ||
          current != thread ||
          pc.target?['pin'] != pin ||
          !pc.ready ||
          pc.busy ||
          pc.history.loading) {
        return;
      }
      if (pc.nextMode != sendingMode || !pc.allowsMode(sendingMode)) {
        notice('执行模式权限已变化，请重新选择后发送');
        return;
      }
      drafts.remove(thread);
      await pc.submit(
        prompt,
        attachment: digest,
        name: file?.name,
        model: sendingOptions.model,
        taskMode: sendingOptions.mode,
        workspace: sendingOptions.workspace,
      );
      if (mounted) {
        input.clear();
        attachment = null;
      }
    } catch (_) {
      notice('附件未发送，请检查连接和文件权限后重试');
    } finally {
      if (mounted) setState(() => sending = false);
    }
  }

  Future<void> choose() async {
    pc.history.list();
    final id = await showModalBottomSheet<String>(
      context: context,
      isScrollControlled: true,
      showDragHandle: true,
      builder: (_) => ThreadList(pc),
    );
    if (!mounted || id == null || !pc.history.enabled || pc.busy) return;
    pc.history.open(
      id,
      onOpened: () {
        drafts[current] = input.text;
        input.text = drafts[id] ?? '';
      },
    );
  }

  final input = TextEditingController();
  final inputFocus = FocusNode();
  late final AppLifecycleListener lifecycle;
  @override
  void initState() {
    super.initState();
    alerts = TaskAlerts(pc, () => setState(() {}));
    lifecycle = AppLifecycleListener(
      onHide: () {
        pc.auth.background();
        alerts.view(page.index, false);
        if (mounted) setState(() {});
      },
      onResume: () {
        final wasHidden = !alerts.foreground;
        alerts.view(page.index, true);
        setState(() {});
        if ((wasHidden && !recognizing) || !pc.ready) pc.foreground();
        unawaited(acceptShortcut());
      },
    );
    if (defaultTargetPlatform == TargetPlatform.iOS) {
      shortcuts.setMethodCallHandler((_) => acceptShortcut());
    }
    unawaited(
      pc.restore().whenComplete(() {
        restored = true;
        WidgetsBinding.instance.addPostFrameCallback((_) => acceptShortcut());
      }),
    );
  }

  @override
  void dispose() {
    if (defaultTargetPlatform == TargetPlatform.iOS) {
      shortcuts.setMethodCallHandler(null);
    }
    pages.dispose();
    alerts.dispose();
    lifecycle.dispose();
    pc.dispose();
    input.dispose();
    inputFocus.dispose();
    super.dispose();
  }

  void clearComposer() {
    input.clear();
    drafts.clear();
    options = const ComposerOptions();
    attachment = null;
    if (pages.hasClients) pages.jumpToPage(0);
    page = HomePage.conversation;
    alerts.view(0, alerts.foreground);
  }

  Future<bool> confirmSwitch(String title, String detail) async {
    return await showDialog<bool>(
          context: context,
          builder: (ctx) => AlertDialog(
            title: Text(title),
            content: Text(detail),
            actions: [
              TextButton(
                onPressed: () => Navigator.pop(ctx),
                child: const Text('取消'),
              ),
              FilledButton(
                onPressed: () => Navigator.pop(ctx, true),
                child: const Text('继续'),
              ),
            ],
          ),
        ) ??
        false;
  }

  Future<void> switchComputer({Data? invite, String? pin}) async {
    if (pc.changing || sending || pc.files.working) return;
    if (invite != null && pc.computers.containsKey(invite['pin'])) {
      if (!await confirmSwitch(
        '重新配对这台电脑？',
        '确认配对后会替换旧凭据，旧身份的会话和权限将不可用。切换已配对电脑可直接在「设备与设置」中选择。',
      )) {
        return;
      }
    }
    if (!mounted) return;
    if (pc.busy ||
        input.text.isNotEmpty ||
        drafts.values.any((d) => d.isNotEmpty) ||
        attachment != null) {
      if (!await confirmSwitch(
        '切换电脑？',
        '未发送的草稿和附件将清空。原电脑上的任务会继续运行，切回后可查看进度。',
      )) {
        return;
      }
    }
    if (!mounted || pc.changing) return;
    clearComposer();
    if (invite != null) {
      unawaited(pc.connect(invite));
    } else {
      await pc.select(pin!);
    }
  }

  Future<void> scan() async {
    final target = await Navigator.push<Data>(
      context,
      MaterialPageRoute(builder: (_) => const Scan()),
    );
    if (target != null && mounted) await switchComputer(invite: target);
  }

  Future<void> forget() async {
    final ok = await showDialog<bool>(
      context: context,
      builder: (ctx) => AlertDialog(
        title: const Text('忘记这台电脑？'),
        content: const Text('将清除手机上的连接凭据。请同时在电脑端撤销设备。正在执行的任务会继续。'),
        actions: [
          TextButton(
            onPressed: () => Navigator.pop(ctx),
            child: const Text('取消'),
          ),
          FilledButton(
            onPressed: () => Navigator.pop(ctx, true),
            child: const Text('忘记'),
          ),
        ],
      ),
    );
    if (ok == true && mounted) {
      clearComposer();
      await pc.forget();
    }
  }

  Widget composer(BuildContext context, bool locked) {
    final colors = Theme.of(context).colorScheme;
    final file = attachment;
    final enabled = pc.ready && !locked && !pc.busy && !pc.history.loading;
    return Padding(
      padding: const EdgeInsets.fromLTRB(14, 4, 14, 8),
      child: Column(
        children: [
          if (!pc.ready)
            Row(
              children: [
                Expanded(
                  child: Text(
                    '电脑离线，草稿可继续编辑',
                    style: Theme.of(context).textTheme.bodySmall,
                  ),
                ),
                TextButton(
                  onPressed: pc.changing ? null : pc.foreground,
                  child: const Text('重连'),
                ),
              ],
            ),
          ListenableBuilder(
            listenable: inputFocus,
            builder: (_, child) => AnimatedContainer(
              duration: motion(context, 200),
              decoration: BoxDecoration(
                boxShadow: [
                  BoxShadow(
                    color: colors.primary.withValues(
                      alpha: inputFocus.hasFocus ? .13 : .065,
                    ),
                    blurRadius: 20,
                    offset: const Offset(0, 4),
                  ),
                ],
                border: Border.all(
                  color: inputFocus.hasFocus
                      ? colors.primary
                      : colors.outlineVariant,
                  width: 1.4,
                ),
                color: colors.surface,
                borderRadius: BorderRadius.circular(24),
              ),
              child: child,
            ),
            child: Padding(
              padding: const EdgeInsets.fromLTRB(8, 4, 8, 8),
              child: Column(
                children: [
                  if (file != null)
                    ListTile(
                      dense: true,
                      leading: const Icon(Icons.attach_file),
                      title: Text(
                        file.name,
                        maxLines: 1,
                        overflow: TextOverflow.ellipsis,
                      ),
                      subtitle: sending
                          ? LinearProgressIndicator(value: pc.files.progress)
                          : null,
                      trailing: IconButton(
                        tooltip: '移除附件',
                        onPressed: sending
                            ? null
                            : () => setState(() => attachment = null),
                        icon: const Icon(Icons.close),
                      ),
                    ),
                  if (!voiceMode || input.text.isNotEmpty)
                    ListenableBuilder(
                      listenable: inputFocus,
                      builder: (context, _) => TextField(
                        enabled: !sending && !recognizing,
                        readOnly: voiceMode,
                        onTap: voiceMode
                            ? () {
                                setState(() => voiceMode = false);
                                inputFocus.requestFocus();
                              }
                            : null,
                        controller: input,
                        focusNode: inputFocus,
                        onTapOutside: (_) => inputFocus.unfocus(),
                        minLines: 1,
                        maxLines: 4,
                        maxLength: 8000,
                        decoration: InputDecoration(
                          filled: false,
                          hintText: pc.ready ? '给 KKBot 发送消息' : '离线 · 可编辑草稿',
                          border: InputBorder.none,
                          enabledBorder: InputBorder.none,
                          counterText: '',
                          suffixIcon: inputFocus.hasFocus
                              ? IconButton(
                                  iconSize: 20,
                                  tooltip: '收起键盘',
                                  icon: const Icon(
                                    Icons.keyboard_hide_outlined,
                                  ),
                                  onPressed: inputFocus.unfocus,
                                )
                              : null,
                        ),
                      ),
                    ),
                  if (voiceMode)
                    VoiceInput(
                      enabled: !locked && !pc.history.loading,
                      capture: capture,
                    ),
                  Row(
                    children: [
                      Expanded(
                        child: Align(
                          alignment: Alignment.centerLeft,
                          child: Tooltip(
                            message: '发送设置',
                            child: TextButton(
                              onPressed: enabled ? configureComposer : null,
                              style: TextButton.styleFrom(
                                backgroundColor: colors.secondaryContainer,
                                minimumSize: const Size(44, 30),
                                textStyle: const TextStyle(
                                  fontSize: 13,
                                  fontWeight: FontWeight.w600,
                                ),
                                shape: const StadiumBorder(),
                                padding: const EdgeInsets.symmetric(
                                  horizontal: 10,
                                  vertical: 4,
                                ),
                              ),
                              child: Row(
                                mainAxisSize: MainAxisSize.min,
                                children: [
                                  const Icon(Icons.tune_rounded, size: 16),
                                  const SizedBox(width: 4),
                                  Flexible(
                                    child: Text(
                                      pc.nextMode == ExecutionMode.safe
                                          ? '发送设置'
                                          : '设置 · ${pc.nextMode == ExecutionMode.auto ? "自动" : "授权"}',
                                      maxLines: 1,
                                      overflow: TextOverflow.ellipsis,
                                    ),
                                  ),
                                ],
                              ),
                            ),
                          ),
                        ),
                      ),
                      if (pc.files.allowed)
                        IconButton(
                          iconSize: 20,
                          tooltip: '添加附件',
                          onPressed: enabled && pc.files.enabled
                              ? attach
                              : null,
                          icon: const Icon(Icons.add_rounded),
                        ),
                      if (defaultTargetPlatform == TargetPlatform.iOS) ...[
                        IconButton(
                          iconSize: 20,
                          tooltip: '从图片提取文字',
                          onPressed: locked || pc.history.loading
                              ? null
                              : () => capture(
                                  () => recognize(context, hint: 'image'),
                                ),
                          icon: recognizing && !voiceMode
                              ? const SizedBox.square(
                                  dimension: 18,
                                  child: CircularProgressIndicator(
                                    strokeWidth: 2,
                                  ),
                                )
                              : const Icon(Icons.document_scanner_outlined),
                        ),
                        IconButton(
                          iconSize: 20,
                          tooltip: voiceMode ? '切换到文字模式' : '切换到语音模式',
                          onPressed: locked
                              ? null
                              : () {
                                  inputFocus.unfocus();
                                  setState(() => voiceMode = !voiceMode);
                                },
                          icon: Icon(
                            voiceMode
                                ? Icons.keyboard_outlined
                                : Icons.mic_none_rounded,
                          ),
                        ),
                      ],
                      ListenableBuilder(
                        listenable: input,
                        builder: (_, _) => IconButton.filled(
                          tooltip: pc.busy ? '停止任务' : '发送',
                          style: IconButton.styleFrom(
                            minimumSize: const Size.square(34),
                            fixedSize: const Size.square(34),
                            tapTargetSize: MaterialTapTargetSize.padded,
                            padding: EdgeInsets.zero,
                            iconSize: 20,
                            backgroundColor: pc.busy
                                ? colors.error
                                : colors.primary,
                            foregroundColor: pc.busy
                                ? colors.onError
                                : colors.onPrimary,
                            disabledBackgroundColor: colors.secondaryContainer,
                            disabledForegroundColor: colors.primary.withValues(
                              alpha: .55,
                            ),
                            shape: const CircleBorder(),
                          ),
                          icon: AnimatedSwitcher(
                            duration: motion(context, 200),
                            child: Icon(
                              pc.busy
                                  ? Icons.stop_rounded
                                  : Icons.arrow_upward_rounded,
                              key: ValueKey(pc.busy),
                            ),
                          ),
                          onPressed: !pc.ready
                              ? null
                              : pc.busy
                              ? pc.canStop
                                    ? pc.stop
                                    : null
                              : enabled &&
                                    input.text.trim().isNotEmpty &&
                                    (file == null || pc.files.enabled)
                              ? send
                              : null,
                        ),
                      ),
                    ],
                  ),
                ],
              ),
            ),
          ),
        ],
      ),
    );
  }

  @override
  Widget build(BuildContext context) => ListenableBuilder(
    listenable: pc,
    builder: (context, _) {
      final colors = Theme.of(context).colorScheme;
      final locked = recognizing || sending || pc.files.working || pc.changing;
      final paired = pc.target != null && !pc.target!.containsKey('token');
      final pending = pc.latest?.pending.values.firstOrNull;
      final taskStatus = pending == null
          ? alerts.unread
          : pending['type'] == 'approval_request'
          ? '待授权'
          : '待回答';
      final devices = ComputerList(
        pc,
        scan: locked ? null : scan,
        select: locked ? null : (pin) => switchComputer(pin: pin),
        forget: locked ? null : forget,
      );
      return Scaffold(
        appBar: AppBar(
          centerTitle: false,
          toolbarHeight: 56,
          titleSpacing: paired ? 8 : 18,
          shape: Border(
            bottom: BorderSide(color: colors.outlineVariant, width: .6),
          ),
          title: paired
              ? Row(
                  children: [
                    IconButton(
                      tooltip: '${computerLabel(pc.target!)} · ${pc.status}',
                      onPressed: () => devices.openDetails(context),
                      padding: EdgeInsets.zero,
                      icon: Stack(
                        clipBehavior: Clip.none,
                        children: [
                          const BotAvatar(34),
                          Positioned(
                            right: -3,
                            bottom: -2,
                            child: Container(
                              width: 12,
                              height: 12,
                              decoration: BoxDecoration(
                                shape: BoxShape.circle,
                                border: Border.all(
                                  color: Theme.of(
                                    context,
                                  ).scaffoldBackgroundColor,
                                  width: 2,
                                ),
                                color: pc.ready
                                    ? const Color(0xff32bd64)
                                    : colors.outline,
                              ),
                            ),
                          ),
                        ],
                      ),
                    ),
                    Expanded(
                      child: HomeMenu(
                        page: page,
                        taskStatus: taskStatus,
                        onSelect: navigate,
                      ),
                    ),
                  ],
                )
              : const Text(
                  'KKBot',
                  style: TextStyle(
                    fontSize: 23,
                    letterSpacing: -.8,
                    fontWeight: FontWeight.w900,
                  ),
                ),
          actions: [
            if (paired)
              PopupMenuButton<String>(
                tooltip: '更多操作',
                icon: const Icon(Icons.more_horiz_rounded),
                onSelected: (action) async {
                  if (pc.target == null) return;
                  if (action == 'device') {
                    devices.openDetails(context);
                  } else if (action == 'live') {
                    final started = await alerts.startLive();
                    notice(started ? '锁屏已显示任务阶段' : '无法显示，请检查 iOS 实时活动设置');
                  } else if (pc.history.enabled &&
                      !locked &&
                      attachment == null) {
                    if (action == 'history') {
                      await choose();
                    } else if (action == 'new' &&
                        !pc.busy &&
                        pc.turns.isNotEmpty) {
                      drafts[current] = input.text;
                      pc.history.fresh();
                      input.text = drafts['new'] ?? '';
                    }
                  }
                },
                itemBuilder: (_) => [
                  if (page == HomePage.conversation &&
                      pc.history.supported) ...[
                    PopupMenuItem(
                      value: 'history',
                      enabled:
                          pc.history.enabled && !locked && attachment == null,
                      child: const Text('历史会话'),
                    ),
                    PopupMenuItem(
                      value: 'new',
                      enabled:
                          pc.history.enabled &&
                          !locked &&
                          attachment == null &&
                          !pc.busy &&
                          pc.turns.isNotEmpty,
                      child: const Text('新建会话'),
                    ),
                  ],
                  if (page.index <= HomePage.tasks.index &&
                      pc.ready &&
                      pc.busy &&
                      pc.latest?.run != null &&
                      defaultTargetPlatform == TargetPlatform.iOS)
                    const PopupMenuItem(
                      value: 'live',
                      child: Text('在锁屏显示当前任务'),
                    ),
                  const PopupMenuItem(value: 'device', child: Text('设备详情')),
                ],
              ),
            if (!paired && pc.target != null && pc.code.isEmpty)
              IconButton(
                tooltip: '取消配对',
                onPressed: locked ? null : forget,
                icon: const Icon(Icons.link_off_rounded),
              ),
          ],
        ),
        body: SafeArea(
          child: Reveal(
            key: ValueKey(paired),
            child: paired
                ? PageView(
                    controller: pages,
                    onPageChanged: pageChanged,
                    children: [
                      Column(
                        children: [
                          if (pc.history.loading)
                            const LinearProgressIndicator(),
                          if (pc.history.error != null) Text(pc.history.error!),
                          Expanded(
                            child: pc.turns.isEmpty
                                ? ChatStart(
                                    onPrompt: locked || voiceMode
                                        ? null
                                        : (prompt) {
                                            final draft = input.text;
                                            final text = draft.isEmpty
                                                ? prompt
                                                : '$draft\n$prompt';
                                            if (text.characters.length > 8000) {
                                              notice('草稿已达到字数上限');
                                              return;
                                            }
                                            input.value = TextEditingValue(
                                              text: text,
                                              selection:
                                                  TextSelection.collapsed(
                                                    offset: text.length,
                                                  ),
                                            );
                                            inputFocus.requestFocus();
                                          },
                                  )
                                : ListView.builder(
                                    key: PageStorageKey((
                                      pc.target?['pin'],
                                      current,
                                    )),
                                    reverse: true,
                                    keyboardDismissBehavior:
                                        ScrollViewKeyboardDismissBehavior
                                            .onDrag,
                                    padding: const EdgeInsets.all(18),
                                    itemCount:
                                        pc.turns.length +
                                        (pc.history.earlier == null ? 0 : 1),
                                    itemBuilder: (context, i) {
                                      if (i == pc.turns.length) {
                                        return Earlier(pc);
                                      }
                                      final t =
                                          pc.turns[pc.turns.length - i - 1];
                                      return TurnView(
                                        pc,
                                        t,
                                        key: ValueKey(t.id),
                                        onReuse: locked || pc.busy
                                            ? null
                                            : reuse,
                                      );
                                    },
                                  ),
                          ),
                          composer(context, locked),
                        ],
                      ),
                      TaskCenter(
                        pc,
                        () => navigate(HomePage.conversation),
                        foreground: alerts.foreground && page == HomePage.tasks,
                      ),
                      LibraryPage(pc),
                      devices,
                    ],
                  )
                : Center(
                    child: SingleChildScrollView(
                      padding: const EdgeInsets.fromLTRB(24, 16, 24, 28),
                      child: ConstrainedBox(
                        constraints: const BoxConstraints(maxWidth: 440),
                        child: Column(
                          children: [
                            const BotAvatar(96),
                            const SizedBox(height: 28),
                            Text(
                              pc.code.isEmpty ? '连接你的电脑' : '核对配对码',
                              style: TextStyle(
                                fontSize: 30,
                                fontWeight: FontWeight.w800,
                              ),
                            ),
                            const SizedBox(height: 14),
                            Text(
                              pc.code.isEmpty
                                  ? '从手机给电脑上的 KKBot 发送任务。'
                                  : '请在电脑上核对以下数字，然后允许这台手机连接。',
                              textAlign: TextAlign.center,
                              style: TextStyle(
                                height: 1.5,
                                color: colors.onSurfaceVariant,
                                fontSize: 15,
                              ),
                            ),
                            const SizedBox(height: 20),
                            if (pc.code.isNotEmpty) ...[
                              Card(
                                color: colors.secondaryContainer,
                                child: Padding(
                                  padding: const EdgeInsets.symmetric(
                                    horizontal: 24,
                                    vertical: 16,
                                  ),
                                  child: Text(
                                    pc.code,
                                    style: const TextStyle(
                                      fontSize: 36,
                                      letterSpacing: 4,
                                    ),
                                  ),
                                ),
                              ),
                              const SizedBox(height: 10),
                              Text(pc.status, textAlign: TextAlign.center),
                              const SizedBox(height: 12),
                              OutlinedButton(
                                onPressed: locked ? null : forget,
                                child: const Text('取消配对'),
                              ),
                            ] else ...[
                              const PairSteps(),
                            ],
                            const SizedBox(height: 24),
                            if (pc.previous != null)
                              TextButton(
                                onPressed: locked
                                    ? null
                                    : () => switchComputer(pin: pc.previous!),
                                child: Text('返回 ${pc.computers[pc.previous]}'),
                              ),
                            if (pc.code.isEmpty) ...[
                              FilledButton.icon(
                                style: FilledButton.styleFrom(
                                  minimumSize: const Size(double.infinity, 56),
                                  textStyle: const TextStyle(
                                    fontSize: 17,
                                    fontWeight: FontWeight.w700,
                                  ),
                                ),
                                onPressed: locked ? null : scan,
                                icon: const Icon(Icons.qr_code_scanner),
                                label: const Text('扫码连接电脑'),
                              ),
                              const SizedBox(height: 14),
                              if (pc.status != "尚未连接")
                                Text(pc.status, textAlign: TextAlign.center),
                              if (pc.canRetry)
                                TextButton.icon(
                                  onPressed: pc.retryInvitation,
                                  icon: const Icon(Icons.refresh),
                                  label: const Text('重新连接'),
                                ),
                            ],
                          ],
                        ),
                      ),
                    ),
                  ),
          ),
        ),
      );
    },
  );
}

class Scan extends StatefulWidget {
  const Scan({super.key});
  @override
  State<Scan> createState() => _ScanState();
}

class _ScanState extends State<Scan> {
  bool finished = false;
  String hint = '将电脑上的配对码放入画面';
  @override
  Widget build(BuildContext context) => Scaffold(
    appBar: AppBar(title: const Text('扫码配对')),
    body: SafeArea(
      child: Column(
        children: [
          Expanded(
            child: MobileScanner(
              errorBuilder: (_, _) =>
                  const Center(child: Text('无法使用相机，请在系统设置中允许相机权限')),
              onDetect: (capture) {
                if (finished || !mounted) return;
                final value = capture.barcodes.firstOrNull?.rawValue;
                if (value == null) return;
                try {
                  final target = invitation(value);
                  finished = true;
                  Navigator.pop(context, target);
                } catch (_) {
                  setState(() => hint = '二维码无效或已过期，请重新生成');
                }
              },
            ),
          ),
          Padding(padding: const EdgeInsets.all(22), child: Text(hint)),
        ],
      ),
    ),
  );
}
