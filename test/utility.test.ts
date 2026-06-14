import { describe, it, expect, mock, beforeEach } from 'bun:test';
import { FetchDataStep } from '../src/steps/fetchDataStep';
import { FlattenDataStep } from '../src/steps/flattenDataStep';
import { PipelineContext } from '../src/types';
import fs from 'fs/promises';
import { join } from 'path';

describe('Sequencer Utility', () => {

  describe('FlattenDataStep', () => {
    it('should flatten nested JSON objects', async () => {
      const step = new FlattenDataStep();
      const initialContext: PipelineContext = {
        inputSource: 'dummy',
        outputPath: 'dummy',
        rawJson: [
          {
            id: 1,
            user: {
              name: 'John',
              address: {
                city: 'NY'
              }
            }
          }
        ]
      };

      const result = await step.execute(initialContext);
      expect(result.flattenedData).toBeDefined();
      expect(result.flattenedData![0]).toEqual({
        'id': 1,
        'user.name': 'John',
        'user.address.city': 'NY'
      });
    });

    it('should handle flat arrays', async () => {
        const step = new FlattenDataStep();
        const initialContext: PipelineContext = {
          inputSource: 'dummy',
          outputPath: 'dummy',
          rawJson: [
            { id: 1, name: 'John' },
            { id: 2, name: 'Jane' }
          ]
        };
  
        const result = await step.execute(initialContext);
        expect(result.flattenedData).toBeDefined();
        expect(result.flattenedData![0]).toEqual({ id: 1, name: 'John' });
        expect(result.flattenedData![1]).toEqual({ id: 2, name: 'Jane' });
    });
  });

  describe('FetchDataStep', () => {
    it('should fetch from local file', async () => {
      const testFilePath = join(__dirname, 'test.json');
      await fs.writeFile(testFilePath, JSON.stringify([{ test: 'data' }]));

      const step = new FetchDataStep();
      const initialContext: PipelineContext = {
        inputSource: testFilePath,
        outputPath: 'dummy',
      };

      const result = await step.execute(initialContext);
      expect(result.rawJson).toEqual([{ test: 'data' }]);

      // Cleanup
      await fs.unlink(testFilePath);
    });
  });

  describe('Security Protections', () => {
    it('should prevent SSRF by blocking internal IPs', async () => {
      const step = new FetchDataStep();
      const initialContext: PipelineContext = {
        inputSource: 'http://127.0.0.1/secret',
        outputPath: 'dummy',
      };
      await expect(step.execute(initialContext)).rejects.toThrow('Security Error: Fetching from internal or private IP addresses is forbidden.');
    });

    it('should prevent stack overflows by limiting nesting depth', async () => {
      const step = new FlattenDataStep();
      let deepObj: any = { value: 'test' };
      // Create an object 52 levels deep
      for (let i = 0; i < 52; i++) {
        deepObj = { nested: deepObj };
      }

      const initialContext: PipelineContext = {
        inputSource: 'dummy',
        outputPath: 'dummy',
        rawJson: [deepObj]
      };
      
      await expect(step.execute(initialContext)).rejects.toThrow('Security Error: Maximum JSON nesting depth of 50 exceeded.');
    });
  });

});
