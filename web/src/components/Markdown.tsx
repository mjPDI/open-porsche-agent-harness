import ReactMarkdown from "react-markdown";
import remarkGfm from "remark-gfm";
import "./Markdown.css";

interface MarkdownProps {
  children: string;
  className?: string;
}

export default function Markdown({ children, className }: MarkdownProps) {
  return (
    <div className={`markdown ${className ?? ""}`.trim()}>
      <ReactMarkdown
        remarkPlugins={[remarkGfm]}
        components={{
          // Open links in new tab
          a: ({ children: linkChildren, ...props }) => (
            <a {...props} target="_blank" rel="noopener noreferrer">
              {linkChildren}
            </a>
          ),
          // Fenced code blocks
          code: ({ className: codeClass, children: codeChildren, ...props }) => {
            const isBlock = codeClass?.startsWith("language-");
            if (isBlock) {
              return (
                <code className={`code-block ${codeClass ?? ""}`} {...props}>
                  {codeChildren}
                </code>
              );
            }
            return (
              <code className="code-inline" {...props}>
                {codeChildren}
              </code>
            );
          },
        }}
      >
        {children}
      </ReactMarkdown>
    </div>
  );
}
