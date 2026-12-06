import Link from 'next/link';
import ReactMarkdown from 'react-markdown';
import remarkGfm from 'remark-gfm';

export const MENTION_RE = /(?<![\w.@-])@[a-zA-Z0-9_-]{3,100}/g;

type MdNode = { type: string; value?: string; url?: string; children?: MdNode[] };

const MENTION_SKIP = new Set(['link', 'linkReference', 'inlineCode', 'code', 'image']);

function splitMentions(text: string): MdNode[] | null {
  const out: MdNode[] = [];
  let last = 0;
  for (const m of text.matchAll(MENTION_RE)) {
    const start = m.index ?? 0;
    if (start > last) out.push({ type: 'text', value: text.slice(last, start) });
    out.push({
      type: 'link',
      url: `/community/users/${m[0].slice(1).toLowerCase()}`,
      children: [{ type: 'text', value: m[0] }],
    });
    last = start + m[0].length;
  }
  if (out.length === 0) return null;
  if (last < text.length) out.push({ type: 'text', value: text.slice(last) });
  return out;
}

function walkMentions(node: MdNode) {
  if (!node.children || MENTION_SKIP.has(node.type)) return;
  node.children = node.children.flatMap((child) => {
    if (child.type === 'text' && child.value) return splitMentions(child.value) ?? [child];
    walkMentions(child);
    return [child];
  });
}

function remarkMentions() {
  return (tree: MdNode) => walkMentions(tree);
}

const MARKDOWN_COMPONENTS = {
  p: (props: React.ComponentPropsWithoutRef<'p'>) => (
    <p className="mb-2 text-sm text-[#333333] last:mb-0" {...props} />
  ),
  strong: (props: React.ComponentPropsWithoutRef<'strong'>) => (
    <strong className="font-semibold" {...props} />
  ),
  em: (props: React.ComponentPropsWithoutRef<'em'>) => <em className="italic" {...props} />,
  ul: (props: React.ComponentPropsWithoutRef<'ul'>) => (
    <ul className="mb-2 list-disc pl-5 text-sm text-[#333333]" {...props} />
  ),
  ol: (props: React.ComponentPropsWithoutRef<'ol'>) => (
    <ol className="mb-2 list-decimal pl-5 text-sm text-[#333333]" {...props} />
  ),
  blockquote: (props: React.ComponentPropsWithoutRef<'blockquote'>) => (
    <blockquote className="mb-2 border-l-2 border-[#d8dcde] pl-3 text-sm italic text-[#68737d]" {...props} />
  ),
  a: ({ node: _node, href, ...props }: React.ComponentPropsWithoutRef<'a'> & { node?: unknown }) =>
    href?.startsWith('/community/users/') ? (
      <Link href={href} className="text-[#1f73b7] hover:underline" {...props} />
    ) : (
      <a className="text-[#1f73b7] hover:underline" target="_blank" rel="noreferrer" href={href} {...props} />
    ),
  img: ({ node: _node, ...props }: React.ComponentPropsWithoutRef<'img'> & { node?: unknown }) => (
    // eslint-disable-next-line @next/next/no-img-element -- ảnh upload do user, không biết trước kích thước
    <img className="my-2 max-h-[28rem] max-w-full rounded" alt="" {...props} />
  ),
  code: ({ node: _node, ...props }: React.ComponentPropsWithoutRef<'code'> & { node?: unknown }) => (
    <code className="rounded bg-[#f4f5f6] px-1 font-mono text-xs" {...props} />
  ),
  pre: ({ node: _node, ...props }: React.ComponentPropsWithoutRef<'pre'> & { node?: unknown }) => (
    <pre
      className="mb-2 overflow-x-auto rounded bg-[#f4f5f6] p-3 text-xs [&_code]:bg-transparent [&_code]:p-0"
      {...props}
    />
  ),
  table: (props: React.ComponentPropsWithoutRef<'table'>) => (
    <table className="mb-2 w-full border-collapse text-left text-sm text-[#333333]" {...props} />
  ),
  th: (props: React.ComponentPropsWithoutRef<'th'>) => (
    <th className="border-b border-[#d8dcde] px-2 py-1 font-semibold" {...props} />
  ),
  td: (props: React.ComponentPropsWithoutRef<'td'>) => (
    <td className="border-b border-[#e9ebed] px-2 py-1" {...props} />
  ),
};

export function CommunityMarkdown({ children, mentions = false }: { children: string; mentions?: boolean }) {
  return (
    <ReactMarkdown
      remarkPlugins={mentions ? [remarkGfm, remarkMentions] : [remarkGfm]}
      components={MARKDOWN_COMPONENTS}
    >
      {children}
    </ReactMarkdown>
  );
}
