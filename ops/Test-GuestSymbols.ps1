using namespace System.Reflection.Metadata
using namespace System.Reflection.PortableExecutable
#requires -Version 7.5
param([Parameter(Mandatory)][string] $Directory,[switch] $AzureMovie)
$ErrorActionPreference = 'Stop'
Set-StrictMode -Version Latest
$dll = $pdb = $pe = $provider = $null
try {
    $name = if ($AzureMovie) {'Guest'} else {'Fixture'}
    $project = if ($AzureMovie) {'aws-guest'} else {'replay-guest'}
    $dll = [IO.File]::OpenRead((Join-Path $Directory "$name.dll"))
    $pdb = [IO.File]::OpenRead((Join-Path $Directory "$name.pdb"))
    $pe = [PEReader]::new($dll)
    $entries = @($pe.ReadDebugDirectory() | Where-Object Type -eq CodeView)
    if ($entries.Count -ne 1 -or !$entries[0].IsPortableCodeView) { throw 'Expected one Portable PDB' }
    $info = $pe.ReadCodeViewDebugDirectoryData($entries[0])
    $provider = [MetadataReaderProvider]::FromPortablePdbStream($pdb)
    $metadata = $provider.GetMetadataReader()
    $blob = [BlobContentId]::new($metadata.DebugMetadataHeader.Id)
    if ($info.Guid -ne $blob.Guid -or $entries[0].Stamp -ne $blob.Stamp -or $info.Age -ne 1 -or
        $info.Path -cne "/fixture/$project/obj/Release/net10.0-windows/win-x64/$name.pdb") {
        throw 'Symbol identity mismatch'
    }
    foreach ($handle in $metadata.CustomDebugInformation) {
        $kind = $metadata.GetGuid($metadata.GetCustomDebugInformation($handle).Kind)
        if ($kind -in @([guid]'0e8a571b-6926-466e-b4ad-8ab04611f5fe',[guid]'cc110556-a091-4d38-9fec-25ab9a351a6a')) {
            throw 'Embedded source or Source Link'
        }
    }
    $documents = [ordered]@{}
    foreach ($handle in $metadata.Documents) {
        $doc = $metadata.GetDocument($handle)
        $name = $metadata.GetString($doc.Name)
        if (!$name.StartsWith('/fixture/',[StringComparison]::Ordinal) -or $documents.Contains($name)) {
            throw 'Unmapped or repeated document'
        }
        $documents[$name] = [Convert]::ToHexString($metadata.GetBlobBytes($doc.Hash)).ToLowerInvariant()
    }
    ConvertTo-Json -InputObject $documents -Compress
} finally {
    foreach ($resource in @($provider,$pe,$pdb,$dll)) {
        if ($null -ne $resource) { $resource.Dispose() }
    }
}
