import type { Metadata } from "next";
import "./globals.css";

export const metadata: Metadata = {
  title: "题库速查 | 腾讯综合素质测评",
  description: "本机离线题库检索，快速定位题目、答案与 PDF 原页。",
  icons: { icon: "/favicon.svg", shortcut: "/favicon.svg" },
};

export default function RootLayout({ children }: Readonly<{ children: React.ReactNode }>) {
  return <html lang="zh-CN"><body>{children}</body></html>;
}
