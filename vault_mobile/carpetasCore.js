// vault_mobile/carpetasCore.js

/**
 * Genera la lista de carpetas procesadas según reglas de rol y contexto.
 */
function listaCarpetas(items, foldersMeta, privateFolder, role) {
    const isAdmin = role === 'admin';
    const contexts = new Set([...items.map(i => i.context), ...Object.keys(foldersMeta || {})].filter(c => c && typeof c === 'string' && c.trim() !== ''));
    
    let nombres = [];
    if (isAdmin) {
        nombres = ['root', privateFolder, ...Array.from(contexts).filter(c => c !== 'root' && c !== privateFolder && !String(c).startsWith('privado_'))];
    } else {
        nombres = [privateFolder, ...Array.from(contexts).filter(c => c !== 'root' && c !== privateFolder && !c.startsWith('privado_'))];
    }

    const unicos = [...new Set(nombres.filter(n => n && n.trim() !== ''))];

    return unicos.map(name => {
        const itemsInContext = items.filter(i => i.context === name);
        return {
            name: name,
            label: name === 'root' ? 'Timeline' : (name === privateFolder ? 'Mi timeline' : name),
            count: itemsInContext.length,
            coverId: itemsInContext.length > 0 ? itemsInContext[0].id : null
        };
    }).sort((a, b) => {
        const order = ['root', privateFolder];
        const idxA = order.indexOf(a.name);
        const idxB = order.indexOf(b.name);
        
        if (idxA !== -1 && idxB !== -1) return idxA - idxB;
        if (idxA !== -1) return -1;
        if (idxB !== -1) return 1;
        return a.name.localeCompare(b.name);
    });
}

/**
 * Alterna la presencia de un nombre en un Set.
 */
function toggleSeleccion(set, nombre) {
    const nuevoSet = new Set(set);
    if (nuevoSet.has(nombre)) {
        nuevoSet.delete(nombre);
    } else {
        nuevoSet.add(nombre);
    }
    return nuevoSet;
}

/**
 * Obtiene los IDs de los items que pertenecen a los contextos indicados.
 */
function idsDeCarpetas(items, nombres) {
    return items
        .filter(i => nombres.includes(i.context))
        .map(i => i.id);
}


function accionBotonMas(tab, carpetaAbierta, numSeleccionadas) {
    if (tab === 'carpetas') {
        if (!carpetaAbierta && numSeleccionadas !== 1) {
            return 'crear';
        } else {
            return 'subir';
        }
    } else if (tab === 'recuerdos') {
        return 'subir';
    } else {
        return 'subir';
    }
}

module.exports = {
    listaCarpetas,
    toggleSeleccion,
    idsDeCarpetas,
    accionBotonMas
};
