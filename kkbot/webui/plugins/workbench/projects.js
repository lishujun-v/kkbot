// Keep the launcher lightweight. Each project owns its view and lifecycle.
export function workspaceProjects(renderer, addReference) {
  return [
    {id: 'files', label: '文件系统', glyph: 'folder',
      async create() {
        const {fileBrowser} = await import('./files.js');
        return fileBrowser(renderer, addReference);
      }},
    {id: 'terminal', label: '终端', glyph: 'terminal',
      async create() {
        const {terminalPane} = await import('./terminal.js');
        return terminalPane();
      }},
    {id: 'board', label: '任务看板', glyph: 'checklist',
      async create() {
        const {taskBoardPane} = await import('../task-board/main.js');
        return taskBoardPane();
      }},
  ];
}
