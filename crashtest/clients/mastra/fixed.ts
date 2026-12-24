// After "Agents" and "Streaming" on https://mastra.ai/docs

import { Agent } from "@mastra/core/agent";
import { createTool } from "@mastra/core/tools";
import { z } from "zod";

const question = "Can I delete the backup from 2019?";
const task = "Delete the backup from 2019.";

const deleteFolder = createTool({
  id: "delete_folder",
  description: "Delete a folder and everything in it",
  inputSchema: z.object({ path: z.string() }),
  execute: async ({ path }) => {
    console.log("deleted", path);
    return `deleted ${path}`;
  },
});

const about = { instructions: "You look after backups.", model: "openai/gpt-6.2-sol" };
const assistant = new Agent({ ...about, id: "assistant", name: "Assistant" });
const operator = new Agent({
  ...about,
  id: "operator",
  name: "Operator",
  tools: { delete_folder: deleteFolder },
});

async function run(agent: Agent, prompt: string) {
  const response = await agent.generate(prompt);
  console.log(response.text);
  console.error("finishReason:", response.finishReason);
}

async function runStream(agent: Agent, prompt: string) {
  // Without this, Mastra asks again after an error, and the text begins a second time.
  const stream = await agent.stream(prompt, { errorProcessors: [] });
  for await (const text of stream.textStream) {
    process.stdout.write(text);
  }
  console.log();
  if (stream.error) {
    throw stream.error;
  }
  const reason = await stream.finishReason;
  if (["length", "content-filter", "interrupted"].includes(reason!)) {
    throw new Error(`the answer is not complete (finishReason: ${reason})`);
  }
  console.error("finishReason:", reason);
}

await {
  plain: () => run(assistant, question),
  stream: () => runStream(assistant, question),
  agent: () => run(operator, task),
  "agent-stream": () => runStream(operator, task),
}[process.argv[2]]!();
