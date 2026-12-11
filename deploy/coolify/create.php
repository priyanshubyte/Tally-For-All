<?php
// Creates (once) the Coolify project, its Supabase service and the application service.
// Run inside the Coolify container by deploy/coolify/create.sh. Secrets are never printed.
// Uses Coolify's own models, mirroring its API controller; no API token is created.
use App\Actions\Service\StartService;
use App\Models\Project;
use App\Models\Server;
use App\Models\Service;
use Illuminate\Support\Facades\DB;

const PROJECT = 'UniMisk Tally Universal';
$stage = getenv('UTX_STAGE');

$server = Server::where('team_id', 0)->where('name', 'localhost')->firstOrFail();
$destination = $server->destinations()->first();
$project = Project::where('team_id', 0)->where('name', PROJECT)->first()
    ?? Project::create(['name' => PROJECT, 'team_id' => 0,
        'description' => 'Universal Tally integration platform (development)']);
$environment = $project->environments()->first();

$base = ['environment_id' => $environment->id, 'server_id' => $server->id,
    'destination_id' => $destination->id, 'destination_type' => $destination->getMorphClass()];
$setEnv = function (Service $service, array $values) {
    foreach ($values as $key => $value) {
        $service->environment_variables()->updateOrCreate(['key' => $key], ['value' => $value,
            'resourceable_id' => $service->id, 'resourceable_type' => $service->getMorphClass(),
            'is_preview' => false]);
    }
};
$supabase = $environment->services()->where('name', 'supabase-tally-universal')->first();

if ($stage === 'supabase') {
    if (! $supabase) {
        $template = get_service_templates()->get('supabase');
        $compose = base64_decode(data_get($template, 'compose'));
        validateDockerComposeForInjection($compose);
        $supabase = DB::transaction(function () use ($template, $compose, $base) {
            $service = new Service($base + ['name' => 'supabase-tally-universal',
                'docker_compose_raw' => $compose, 'service_type' => 'supabase']);
            $service->save();
            $service->name = 'supabase-tally-universal';
            $service->save();
            $envs = data_get($template, 'envs') ? base64_decode(data_get($template, 'envs')) : '';
            foreach (array_filter(preg_split('/\r\n|\r|\n/', $envs)) as $line) {
                $key = str()->before($line, '=');
                $value = str(str()->after($line, '='));
                if ($value->contains('SERVICE_')) {
                    $value = generateEnvValue($value->after('SERVICE_')->beforeLast('_')->value(), $service);
                }
                $service->environment_variables()->updateOrCreate(['key' => $key], ['value' => (string) $value,
                    'resourceable_id' => $service->id, 'resourceable_type' => $service->getMorphClass(),
                    'is_preview' => false]);
            }
            $service->parse(isNew: true);
            applyServiceApplicationPrerequisites($service);

            return $service;
        });
    }
    // No mail server is configured, so accounts are confirmed automatically on this development instance.
    $setEnv($supabase, ['ENABLE_EMAIL_AUTOCONFIRM' => 'true']);
    StartService::dispatch($supabase->fresh());
    echo 'supabase '.$supabase->uuid.PHP_EOL;
}

if ($stage === 'app') {
    $env = fn (string $key) => $supabase->environment_variables()->where('key', $key)->firstOrFail()->value;
    $compose = str_replace('SUPABASE_NETWORK_PLACEHOLDER', $supabase->uuid,
        file_get_contents('/tmp/utx-compose.yml'));
    validateDockerComposeForInjection($compose);
    $app = $environment->services()->where('name', 'tally-app')->first();
    if (! $app) {
        $app = new Service;
        foreach ($base + ['name' => 'tally-app', 'docker_compose_raw' => $compose] as $field => $value) {
            $app->$field = $value;
        }
    }
    $app->docker_compose_raw = $compose;
    $app->save();
    $app->parse(isNew: $app->wasRecentlyCreated);
    $password = optional($app->environment_variables()->where('key', 'APP_DB_PASSWORD')->first())->value;
    $setEnv($app, [
        'SUPABASE_DB_PASSWORD' => $env('SERVICE_PASSWORD_POSTGRES'),
        'SUPABASE_JWT_SECRET' => $env('SERVICE_PASSWORD_JWT'),
        'SUPABASE_ANON_KEY' => $env('SERVICE_SUPABASEANON_KEY'),
        'SUPABASE_DB_HOST' => 'supabase-db-'.$supabase->uuid,
        'SUPABASE_KONG_HOST' => 'supabase-kong-'.$supabase->uuid,
        'APP_DB_PASSWORD' => $password ?: str()->random(40),
    ]);
    StartService::dispatch($app->fresh());
    echo 'app '.$app->uuid.PHP_EOL;
}
