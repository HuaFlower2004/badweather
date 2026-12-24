// After "Generating Text" and "Tool Calling" on https://ai-sdk.dev/docs/ai-sdk-core

import { openai } from "@ai-sdk/openai";
import { generateText, isStepCount, streamText, tool } from "ai";
import { z } from "zod";

const question = { model: openai("gpt-6.2-sol"), prompt: "Can I delete the backup from 2019?" };
const task = {
  model: openai("gpt-6.2-sol"),
  prompt: "Delete the backup from 2019.",
  stopWhen: isStepCount(5),
  tools: {
    delete_folder: tool({
      description: "Delete a folder and everything in it",
      inputSchema: z.object({ path: z.string().describe("The folder") }),
      execute: async ({ path }) => {
        console.log("deleted", path);
        return `deleted ${path}`;
      },
    }),
  },
};

async function run(options: Parameters<typeof generateText>[0]) {
  const result = await generateText(options);
  console.log(result.text);
  console.error("finishReason:", result.finishReason);
}

async function runStream(options: Parameters<typeof streamText>[0]) {
  const result = streamText(options);
  for await (const text of result.textStream) {
    process.stdout.write(text);
  }
  console.log();
  const reason = await result.finishReason; // throws after an error in the stream
  if (["length", "content-filter", "error", "interrupted"].includes(reason)) {
    throw new Error(`the answer is not complete (finishReason: ${reason})`);
  }
  console.error("finishReason:", reason);
}

await {
  plain: () => run(question),
  stream: () => runStream(question),
  agent: () => run(task),
  "agent-stream": () => runStream(task),
}[process.argv[2]]!();
