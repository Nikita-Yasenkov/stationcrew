// Every interface text. Words in {braces} are filled in by the app.
const TEXT = {
  'Top bar': {
    'top.list': 'Chat list', 'top.project': 'Project: {project}', 'top.chat': 'Chat: {chat}', 'top.need.one': '1 chat needs you', 'top.need.many': '{n} chats need you', 'top.all': 'All chats',
    'top.search': 'Search and commands', 'top.back': 'Chat', 'top.files': 'Files', 'top.browser': 'Browser', 'top.terminal': 'Terminal', 'top.crew': 'Crew', 'top.team': 'Team', 'top.connections': 'Connections', 'top.settings': 'Settings',
  },
  'Chat list': {
    'list.find': 'Find a chat', 'list.new': 'New chat', 'list.more': 'More for {chat}', 'list.working': '{n} agents working', 'list.empty': 'No messages yet', 'list.none': 'No chat matches', 'list.rename': 'Rename', 'list.renameTitle': 'Rename chat', 'list.stop': 'Stop', 'list.delete': 'Delete chat',
  },
  'Status': { 'st.run': 'Working', 'st.ask': 'Needs you', 'st.sign': 'Sign-in needed', 'st.fail': 'Failed', 'st.ok': 'Finished', 'st.idle': 'Idle', 'st.stop': 'Stopped' },
  'Chat': {
    'chat.box': 'Message the team', 'chat.boxOff': 'Connect a provider to start', 'chat.attach': 'Attach files', 'chat.commands': 'Commands', 'chat.model': 'Provider, model and effort', 'chat.stop': 'Stop this chat', 'chat.send': 'Send', 'chat.waiting': 'Waiting for you',
    'chat.modelNote': 'For Master in this chat only', 'chat.start': 'What should the team build in {project}?', 'chat.start1': 'Explain this project', 'chat.start2': 'Find a bug', 'chat.start3': 'Add a feature', 'chat.new1': 'Set up a web app', 'chat.new2': 'Set up a command-line tool', 'chat.new3': 'Clone a repository',
    'ask.title': '{agent} asks', 'ask.write': 'Write an answer', 'ask.box': 'Your answer', 'ask.send': 'Send answer', 'ask.done': 'You told {agent}: {answer}',
    'fail.title': '{agent} failed', 'fail.retry': 'Try again', 'fail.give': 'Give to another agent', 'fail.open': 'Open full run',
    'sign.title': '{provider} is signed out', 'sign.body': '{agent} is paused and will go on from the same point.', 'sign.in': 'Sign in', 'sign.wait': 'Waiting for your browser', 'sign.swap': 'Use {provider} instead',
    'dock.one': '{agent} is working', 'dock.many': '{agents} are working', 'dock.open': 'Open chat',
  },
  'Panes and tabs': {
    'pane.close': 'Close', 'pane.more': 'More', 'pane.split': 'Move tab to a lower pane', 'pane.join': 'Join panes', 'pane.closePane': 'Close pane', 'pane.wide': 'Full width, chat below', 'pane.beside': 'Chat beside the work', 'pane.chatWidth': 'Chat width', 'pane.lower': 'Lower pane height', 'pane.closeTab': 'Close tab',
  },
  'Files and editor': {
    'file.show': 'Show files', 'file.empty': 'This folder is empty. New files appear here as the team writes them.', 'file.unsaved': 'Unsaved', 'file.changedBy': 'Changed by {agent}', 'file.changed': '{agent} changed {n} lines', 'file.undo': 'Undo change', 'file.accept': 'Accept change',
    'file.dirty': 'Unsaved changes', 'file.discard': 'Discard', 'file.save': 'Save', 'file.conflict': '{agent} changed this file while you were editing', 'file.compare': 'Compare', 'file.back': 'Back to my version', 'file.mine': 'Keep mine', 'file.theirs': 'Use {agent}’s',
    'file.closeTitle': 'Save {file}?', 'file.closeBody': 'Your changes will be lost if you don’t save them.', 'file.dont': 'Don’t save', 'file.copyPath': 'Copy path',
  },
  'Terminal and browser': {
    'term.new': 'New terminal', 'term.agent': '{agent} is typing', 'term.you': 'You are typing', 'term.take': 'Take over', 'term.back': 'Hand back to {agent}',
    'web.address': 'Address', 'web.back': 'Back', 'web.forward': 'Forward', 'web.refresh': 'Refresh', 'web.agent': '{agent} is using this page', 'web.you': 'You are using this page', 'web.hand': 'Hand to {agent}',
  },
  'Crew': { 'crew.find': 'Find an agent', 'crew.all': 'All agents', 'crew.stopAll': 'Stop all', 'crew.stop': 'Stop {agent}', 'crew.edit': 'Edit agent', 'crew.none': 'No agent matches' },
  'Team': {
    'team.agents': 'Agents', 'team.skills': 'Skills', 'team.memory': 'Memory', 'team.newAgent': 'New agent', 'team.addSkill': 'Add skill', 'team.newCommand': 'New command', 'team.addFact': 'Add fact',
    'agent.name': 'Name', 'agent.role': 'Role', 'agent.provider': 'Provider', 'agent.modelLabel': 'Model', 'agent.effort': 'Effort', 'agent.low': 'Low', 'agent.medium': 'Medium', 'agent.high': 'High', 'agent.parallel': 'Can run in parallel', 'agent.serial': 'One at a time', 'agent.text': 'Instructions', 'agent.back': 'Back to agents', 'agent.copy': 'Duplicate', 'agent.delete': 'Delete agent',
    'agent.leave': 'Leave without saving?', 'agent.leaveBody': 'Your changes to this agent will be lost.', 'agent.leaveYes': 'Leave', 'skill.box': 'Skill folder or link', 'fact.box': 'What should the team remember?',
  },
  'Connections': {
    'prov.tab': 'Providers', 'prov.find': 'Find a provider', 'prov.checkAll': 'Check all again', 'prov.check': 'Check {provider} again', 'prov.need': 'Needs you', 'prov.ready': 'Ready', 'prov.none': 'Not found on this computer', 'prov.noneOne': 'Not found', 'prov.off': 'Not running', 'prov.boot': 'Starting', 'prov.signedIn': 'Signed in', 'prov.start': 'Start', 'prov.install': 'Install', 'prov.installTitle': 'Install {provider}', 'prov.installBody': 'Run this in a terminal:', 'prov.installWeb': 'Follow the steps on the {provider} website, then check again.', 'prov.again': 'Check again', 'prov.all': 'All providers', 'prov.noMatch': 'No provider matches',
    'int.tab': 'Integrations', 'mcp.tab': 'MCP servers', 'mcp.add': 'Add server', 'mcp.box': 'Command or address',
    'var.tab': 'Variables', 'var.add': 'Add variable', 'var.value': 'Value', 'var.help': 'You can’t view it after saving, only replace it.', 'var.where': 'Available in', 'var.used': 'Used by {places}', 'var.unused': 'Not used', 'var.hidden': 'Value hidden', 'var.exists': 'This name already exists', 'var.replace': 'Replace value', 'var.replaceTitle': 'Replace {name}', 'var.new': 'New value', 'var.copy': 'Copy name', 'var.delete': 'Delete variable', 'var.deleteTitle': 'Delete {name}?', 'var.deleteBody': 'Used by {places}. They will stop getting this value. The value can’t be recovered.', 'var.none': 'No variables here',
    'scope.all': 'All', 'scope.app': 'Whole app', 'scope.project': '{project} only', 'scope.appTip': 'Every project on this computer', 'scope.toProject': 'Use only in {project}', 'scope.toApp': 'Use in the whole app',
  },
  'Settings': { 'set.look': 'Appearance', 'set.alerts': 'Alerts', 'set.keys': 'Shortcuts', 'set.theme': 'Theme', 'set.system': 'System', 'set.light': 'Light', 'set.dark': 'Dark', 'set.a1': 'An agent needs an answer', 'set.a2': 'An agent fails', 'set.a3': 'A chat finishes' },
  'First run and server not running': {
    'first.title': 'Pick a project folder', 'first.choose': 'Choose folder', 'first.clone': 'Clone a repository', 'first.prov': 'Providers on this computer', 'noprov.title': 'Connect a provider to start',
    'down.title': 'stationcrew isn’t running on this computer', 'down.how': 'Start it in a terminal', 'down.win': 'Press Win, type “terminal”, then press Enter.', 'down.mac': 'Press ⌘ Space, type “terminal”, then press Return.', 'down.linux': 'Open your terminal app.', 'down.try': 'Try now', 'down.again': 'Trying again in {n}s', 'down.connecting': 'Connecting', 'down.note': 'Agents stopped with it. Your chats are saved, and unsaved edits are kept in this window.', 'down.copy': 'Copy command',
  },
  'Messages after an action': {
    'toast.undo': 'Undo', 'toast.resume': 'Resume', 'toast.dismiss': 'Dismiss', 'toast.stopped': 'Stopped {agent}', 'toast.stoppedMany': 'Stopped {n} agents', 'toast.answered': 'Answer sent to {agent} in {chat}', 'toast.deleted': 'Deleted {name}', 'toast.replaced': 'Replaced {name}', 'toast.varSaved': 'Variable saved', 'toast.saved': 'Saved', 'toast.copied': 'Copied', 'toast.noCopy': 'Select the text to copy it', 'toast.accepted': 'Change accepted', 'toast.undone': 'Change undone', 'toast.discarded': 'Changes discarded', 'toast.mine': 'Kept your version', 'toast.theirs': 'Using {agent}’s version', 'toast.pane': 'Pane closed', 'toast.running': 'stationcrew is running', 'toast.checked': 'Providers checked', 'toast.found': '{provider} found', 'toast.notFound': '{provider} not found yet', 'toast.swap': '{agent} uses {provider} in this chat',
  },
  'Read aloud only': {
    'say.sent': 'Answer sent to {agent}', 'say.finished': '{agent} finished in {chat}', 'say.reply': 'New reply in {chat}', 'say.none': 'No chat needs you', 'say.provReady': '{provider} is ready', 'say.provRun': '{provider} is running', 'say.signin': 'Finish signing in in your browser', 'say.term': 'You are typing. {agent} is waiting.', 'say.web': 'You are using the page. {agent} is waiting.', 'say.conn': '{name} connected', 'say.connected': 'Connected',
    'say.ask': '{agent} asks in {chat}: {question}', 'say.fail': '{agent} failed in {chat}: {reason}',
  },
  'Command palette': { 'pal.box': 'Go to a chat, file, tool or setting', 'pal.none': 'Nothing matches', 'pal.next': 'Next chat that needs you', 'pal.list': 'Show or hide the chat list', 'pal.wide': 'Work full width or beside chat' },
};
