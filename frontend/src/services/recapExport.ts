import { SessionRecap } from '../types';

export function formatDuration(seconds: number): string {
  const s = Math.max(0, Math.round(seconds));
  const mins = Math.floor(s / 60);
  const rem = s % 60;
  if (mins === 0) return `${rem}s`;
  return `${mins}m ${rem}s`;
}

export function buildMarkdownRecap(recap: SessionRecap, title = 'CallRizer session recap'): string {
  const dateStr = new Date(recap.generated_at * 1000).toLocaleString();
  const lines: string[] = [
    `# ${title}`,
    `_Generated ${dateStr} · ${recap.total_segments} utterances · ${formatDuration(recap.total_talk_seconds)} talk time_`,
    '',
  ];

  if (recap.speaker_talk_time.length > 0) {
    lines.push('## Speaker participation');
    for (const spk of recap.speaker_talk_time) {
      lines.push(`- **${spk.display_name}**: ${formatDuration(spk.duration_seconds)} (${spk.share_percent}%, ${spk.turn_count} turns)`);
    }
    lines.push('');
  }

  const myTasks = recap.tasks.filter((t) => t.assigned_to.type === 'user');
  const otherTasks = recap.tasks.filter((t) => t.assigned_to.type !== 'user');
  if (recap.tasks.length > 0) {
    lines.push('## Action items');
    for (const t of [...myTasks, ...otherTasks]) {
      const done = t.status === 'completed' ? 'x' : ' ';
      const owner = t.assigned_to.type === 'user' ? 'You' : t.assigned_to.display_name;
      const due = t.deadline_text ? ` · due ${t.deadline_text}` : '';
      lines.push(`- [${done}] **${t.title}** (${owner}${due})`);
    }
    lines.push('');
  }

  if (recap.decisions.length > 0) {
    lines.push('## Decisions');
    for (const d of recap.decisions) {
      lines.push(`- ${d.summary} _(${d.speaker_name})_`);
    }
    lines.push('');
  }

  const openQs = recap.questions.filter((q) => !q.is_answered && q.question_type !== 'rhetorical');
  if (openQs.length > 0) {
    lines.push('## Open questions');
    for (const q of openQs) {
      lines.push(`- **${q.speaker_name}**: "${q.text}"`);
    }
    lines.push('');
  }

  if (recap.bookmarks.length > 0) {
    lines.push('## Bookmarked moments');
    for (const b of recap.bookmarks) {
      lines.push(`- **${b.speaker_display_name || 'Speaker'}**: "${b.text}"`);
    }
    lines.push('');
  }

  if (recap.topics.length > 0) {
    lines.push('## Topics covered');
    for (const t of recap.topics) {
      lines.push(`- **${t.title}**: ${t.summary}`);
    }
    lines.push('');
  }

  return lines.join('\n').trim() + '\n';
}

export function buildSlackRecap(recap: SessionRecap): string {
  const parts: string[] = [`*CallRizer recap* (${formatDuration(recap.total_talk_seconds)} · ${recap.total_segments} turns)`];
  if (recap.decisions.length > 0) {
    parts.push('\n*Decisions:*\n' + recap.decisions.map((d) => `• ${d.summary}`).join('\n'));
  }
  if (recap.tasks.length > 0) {
    parts.push(
      '\n*Action items:*\n' +
        recap.tasks
          .map((t) => {
            const owner = t.assigned_to.type === 'user' ? 'You' : t.assigned_to.display_name;
            const due = t.deadline_text ? ` (due ${t.deadline_text})` : '';
            return `${t.status === 'completed' ? '✅' : '☐'} ${t.title} — _${owner}_${due}`;
          })
          .join('\n')
    );
  }
  const openQs = recap.questions.filter((q) => q.requires_response && !q.is_answered);
  if (openQs.length > 0) {
    parts.push('\n*Open questions for you:*\n' + openQs.map((q) => `• ${q.speaker_name}: "${q.text}"`).join('\n'));
  }
  if (recap.bookmarks.length > 0) {
    parts.push('\n*Bookmarked:*\n' + recap.bookmarks.map((b) => `• ${b.speaker_display_name || 'Speaker'}: "${b.text}"`).join('\n'));
  }
  return parts.join('\n');
}

export function downloadTextFile(filename: string, content: string, mimeType: string): void {
  const blob = new Blob([content], { type: mimeType });
  const url = URL.createObjectURL(blob);
  const a = document.createElement('a');
  a.href = url;
  a.download = filename;
  document.body.appendChild(a);
  a.click();
  a.remove();
  window.setTimeout(() => URL.revokeObjectURL(url), 1000);
}
