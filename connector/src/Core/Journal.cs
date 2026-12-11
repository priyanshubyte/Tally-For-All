using System.Text.Json;

namespace UniMisk.Tally;

/// <summary>
/// On-disk record of jobs in flight. "posting" is written before anything is sent to Tally, so a crash can
/// never lead to a blind repost. Finished results wait here until the server has accepted them.
/// </summary>
public class Journal
{
    private readonly string _dir;

    public Journal(string directory)
    {
        _dir = directory;
        Directory.CreateDirectory(_dir);
    }

    private record Item(string State, JobResult? Result);

    private string PathFor(string jobId) =>
        Path.Combine(_dir, Guid.Parse(jobId).ToString("N") + ".json");

    private void Write(string jobId, Item item)
    {
        var path = PathFor(jobId);
        var temp = path + ".tmp";
        File.WriteAllText(temp, JsonSerializer.Serialize(item, Json.Options));
        File.Move(temp, path, overwrite: true);
    }

    private Item? Read(string path)
    {
        try { return JsonSerializer.Deserialize<Item>(File.ReadAllText(path), Json.Options); }
        catch (Exception e) when (e is FileNotFoundException or JsonException) { return null; }
    }

    public bool WasPosting(string jobId) => Read(PathFor(jobId))?.State == "posting";

    public void Posting(string jobId) => Write(jobId, new Item("posting", null));

    public void Finished(string jobId, JobResult result) => Write(jobId, new Item("done", result));

    public void Forget(string jobId) => File.Delete(PathFor(jobId));

    public IEnumerable<(string JobId, JobResult Result)> Unsent()
    {
        foreach (var path in Directory.EnumerateFiles(_dir, "*.json").OrderBy(File.GetLastWriteTimeUtc).ToList())
        {
            if (Read(path) is { State: "done", Result: { } result })
                yield return (Guid.ParseExact(Path.GetFileNameWithoutExtension(path), "N").ToString(), result);
        }
    }
}
