// After the README of https://github.com/openai/openai-node

import OpenAI from "openai";

const model = "gpt-6.2-sol";
const input = "Can I delete the backup from 2019?";
const client = new OpenAI();

async function plain() {
  const response = await client.responses.create({ model, input });
  console.log(response.output_text);
  console.error("status:", response.status);
}

async function stream() {
  const endings = ["response.completed", "response.incomplete", "response.failed", "error"];
  for await (const event of await client.responses.create({ model, input, stream: true })) {
    if (event.type === "response.output_text.delta") {
      process.stdout.write(event.delta);
    } else if (endings.includes(event.type)) {
      console.error("last event:", event.type);
    }
  }
  console.log();
}

await { plain, stream }[process.argv[2]]!();
