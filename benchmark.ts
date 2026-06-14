import { WatcherDaemon } from './src/watcher';
import fs from 'fs/promises';
import path from 'path';

async function runBenchmark() {
  const inputDir = path.resolve('test_input');
  const outputDir = path.resolve('test_output');
  
  // Clean and create dirs
  await fs.rm(inputDir, { recursive: true, force: true });
  await fs.rm(outputDir, { recursive: true, force: true });
  await fs.mkdir(inputDir, { recursive: true });
  await fs.mkdir(outputDir, { recursive: true });

  const daemon = new WatcherDaemon(inputDir, outputDir);
  
  const sampleData = [{ id: 1, name: 'Test', address: { city: 'NY', zip: '10001' } }];
  let filesGenerated = 0;

  console.log('Starting 10-second watcher test...');
  const start = performance.now();

  const intervalId = setInterval(async () => {
    try {
      const filename = `test_file_${filesGenerated}.json`;
      await fs.writeFile(path.join(inputDir, filename), JSON.stringify(sampleData));
      filesGenerated++;
    } catch (e) {}
  }, 50); // generate a file every 50ms

  // Wait 10 seconds
  await new Promise(resolve => setTimeout(resolve, 10000));
  clearInterval(intervalId);

  // Allow some time for processing the last files
  await new Promise(resolve => setTimeout(resolve, 2000));

  await daemon.close();

  const end = performance.now();
  const timeTakenMs = end - start;

  const outputFiles = await fs.readdir(outputDir);
  console.log(`\nTest Finished in ${(timeTakenMs / 1000).toFixed(2)} seconds`);
  console.log(`Generated JSON files: ${filesGenerated}`);
  console.log(`Processed Excel files: ${outputFiles.length}`);

  // Cleanup
  console.log(`Cleaning up test directories...`);
  await fs.rm(inputDir, { recursive: true, force: true });
  await fs.rm(outputDir, { recursive: true, force: true });
  console.log(`Done.`);
}

runBenchmark().catch(console.error);
