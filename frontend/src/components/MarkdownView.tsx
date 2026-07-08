import Markdown from "react-markdown";
import remarkGfm from "remark-gfm";

export function MarkdownView({ markdown }: { markdown: string }) {
  return (
    <div
      className="markdown space-y-3 text-[14px] leading-relaxed text-stripe-slate
        [&_a]:text-stripe-blurple [&_a]:underline [&_a]:underline-offset-2
        [&_a]:transition-all [&_a]:duration-200 [&_a]:ease-in-out [&_a:hover]:text-stripe-blurple/80
        [&_code]:rounded [&_code]:bg-[#F6F9FC] [&_code]:px-1 [&_code]:py-0.5 [&_code]:font-mono [&_code]:text-[13px]
        [&_pre]:overflow-x-auto [&_pre]:rounded-lg [&_pre]:bg-[#F6F9FC] [&_pre]:p-3
        [&_pre_code]:bg-transparent [&_pre_code]:p-0
        [&_h1]:mt-4 [&_h1]:mb-2 [&_h1]:text-xl [&_h1]:font-semibold [&_h1]:text-stripe-slate
        [&_h2]:mt-4 [&_h2]:mb-2 [&_h2]:text-lg [&_h2]:font-semibold [&_h2]:text-stripe-slate
        [&_h3]:mt-3 [&_h3]:mb-1 [&_h3]:text-base [&_h3]:font-semibold [&_h3]:text-stripe-slate
        [&_p]:text-[14px] [&_p]:text-stripe-slate
        [&_ul]:list-disc [&_ul]:pl-5 [&_ol]:list-decimal [&_ol]:pl-5
        [&_table]:w-full [&_table]:border-collapse
        [&_th]:border-b [&_th]:border-stripe-border [&_th]:py-1 [&_th]:text-left [&_th]:text-[11px] [&_th]:text-stripe-gray
        [&_td]:border-b [&_td]:border-stripe-border [&_td]:py-1 [&_td]:text-[13px]
        [&_hr]:border-stripe-border"
    >
      <Markdown remarkPlugins={[remarkGfm]}>{markdown}</Markdown>
    </div>
  );
}
